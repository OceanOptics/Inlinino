from inlinino.instruments import Instrument
from time import sleep
import re


class Rinko(Instrument):

    REQUIRED_CFG_FIELDS = ['model', 'serial_number', 'module',
                           'log_path', 'log_raw', 'log_products']

    def __init__(self, uuid, cfg, signal, *args, **kwargs):
        super().__init__(uuid, cfg, signal, setup=False, *args, **kwargs)
        # Instrument specific configuration
        self._parser: RinkoCal = None
        self._received_packet = False
        # Default serial communication parameters
        self.default_serial_baudrate = 38400
        self.default_serial_timeout = 1
        # Init Auxiliary Data widget
        self.widget_aux_data_enabled = True
        self.widget_aux_data_variable_names = ['Temp (ºC)', 'Cond. (mS/cm)', 'Turbidity (FTU)', 'FChl (µg/L)']
        # Setup
        self.setup(cfg)

    def setup(self, cfg):
        # Append parameters
        # cfg['variable_names'] = [f'Ch{i}' for i in range(1,13)]
        cfg['variable_names'] = ["pressure","temperature","conductivity","ec_25","chlorophyll_fluorescence","chlorophyll_a","turbidity","do_saturation","do_temperature","ph","ph_temperature","PAR"]
        cfg['variable_units'] = ["mpa", "degC", "mS/cm", "us/cm", "ppb", "ug/l", "FTU", "%", "degC", "", "degC", "umol/m2/s"]
        cfg['variable_precision'] = ['%s'] * len(cfg['variable_names'])
        cfg['separator'] = b','
        cfg['terminator'] = b'\r'
        # Set standard configuration and check cfg input
        super().setup(cfg)
        # Update logger configuration
        self._log_raw.variable_names = []  # Disable header in raw file

    def handle_packet(self, packet, timestamp):
        self._received_packet = True
        super().handle_packet(packet, timestamp)

    def parse(self, packet):
        # Parse Rinko packet
        foo = packet.split(b',')
        if not packet.startswith(b'=01,') or len(foo) != 15:
            raise ValueError(f'Invalid Rinko packet: {packet}')
        return [int(foo[i]) for i in range(2, 14)]

    def handle_data(self, raw, timestamp):
        # TODO Calibrate data
        if self._parser is None:
            raise ValueError('Parser not initialized. Call init_interface() first.')
        data = self._parser.calibrate(raw)
        # Write
        super().handle_data(list(data.values()), timestamp)
        # Format and signal aux data
        self.signal.new_aux_data.emit([
            '%.1f' % data['temperature_c'],
            '%.1f' % data['conductivity_ms_cm'],
            '%.1f' % data['turbidity_ftu'],
            '%.1f' % data['chlorophyll_fluorescence_ppb']
        ])

    def init_interface(self):
        # Query Configuration
        for _retry in range(3):
            header = []
            for i in range(57):
                self._interface.write(b'?01,HEAR,' + str(i).encode() +  b',' + self._terminator)
                header.append(self._interface.read_until(self._terminator))
                sleep(0.05)
            # Setup Parser
            try:
                self._parser = RinkoCal(header)
                break
            except ValueError as e:
                sleep(0.5)
                self.logger.warning(f'Failed to parse Rinko header (attempt {_retry}): {e}')
        else:
            raise ValueError('Failed to parse Rinko header after 3 attempts')
        # Query first data
        self._interface.write(b'?01,NVAL,\r\n')
        sleep(0.05)

    def write_to_interface(self):
        if self._received_packet:
            self._received_packet = False
            sleep(0.10)
            self._interface.write(b'?01,NVAL,\r\n')

    @staticmethod
    def format_aux_data(data):
        return ['%.2f' % v for v in data]


class RinkoCal:
    def __init__(self, header, depth_zero=0):
        self.coefs = []
        self.sensor_types = []
        self.channel_count = None
        self.settings = {'DepthZero': depth_zero}
        self.parse_header(header)

    def parse_header(self, header):
        records = []
        channel_count = None
        sensor_types = []

        for line in header:
            if not line.startswith(b"=01,HEAR,"):
                continue

            fields = line.rstrip(b"\r\n").split(b",")
            if len(fields) < 4:
                continue

            key = fields[2]

            if key == b"Channel":
                channel_count = int(fields[3])
            elif key == b"SensorType":
                codes = fields[3].decode("ascii")
                sensor_types = [
                    codes[i:i + 2] for i in range(0, len(codes), 2)
                ]
            elif re.fullmatch(rb"Ch\d+", key) and len(fields) >= 11:
                try:
                    coefficients = tuple(
                        float(value) for value in fields[3:11]
                    )
                except ValueError:
                    continue
                records.append((key.decode("ascii"), coefficients))
            elif key in (
                    b"ECA", b"ECB", b"ECDeg", b"ECCoef",
                    b"CHLA", b"CHLB", b"DepAdjRho", b"DepthZero",
            ):
                self.settings[key.decode("ascii")] = float(fields[3])

        if channel_count is None:
            raise ValueError("Missing Channel header")
        if len(records) < channel_count:
            raise ValueError(
                f"Expected {channel_count} coefficient records, "
                f"got {len(records)}"
            )
        if len(sensor_types) < channel_count:
            raise ValueError("SensorType does not describe all channels")

        active = records[:channel_count]

        for number, (label, _) in enumerate(active, start=1):
            allowed = {f"Ch{number}"}
            if number == 10:
                allowed.add("Ch9")  # Firmware labels channel 10 as Ch9.

            if label not in allowed:
                raise ValueError(
                    f"Coefficient record {number} is labeled {label}"
                )

        self.channel_count = channel_count
        self.sensor_types = sensor_types[:channel_count]
        self.coefs = [coefficients for _, coefficients in active]

    def calibrate(self, raw, *, depth_zero=None):
        if len(raw) != self.channel_count:
            raise ValueError(
                f"Expected {self.channel_count} raw values, got {len(raw)}"
            )
        if raw[3] == 0:
            raise ValueError("Channel 4 is zero; cannot calculate conductivity")

        def poly(channel, x):
            result = 0.0
            for coefficient in reversed(self.coefs[channel - 1]):
                result = result * x + coefficient
            return result

        pressure_mpa = poly(1, raw[0])
        temperature_c = poly(3, raw[2] / 640.0)
        conductivity_ms_cm = poly(4, raw[4] / raw[3])

        ec_25_us_cm = (
                conductivity_ms_cm * self.settings["ECB"] * 1000.0
                / (
                        1.0
                        + (temperature_c - self.settings["ECDeg"])
                        * self.settings["ECCoef"]
                )
                + self.settings["ECA"]
        )

        chl_flu_ppb = max(0.0, poly(6, raw[5]))
        chl_a_ug_l = max(
            0.0,
            self.settings["CHLA"] + self.settings["CHLB"] * chl_flu_ppb,
        )

        do_temperature_c = poly(9, raw[8])
        A, B, C, D, E, F, G, H = self.coefs[7]
        delta_t = do_temperature_c - 25.0
        q = 1.0 + D * delta_t + F * delta_t ** 2

        # Supply DepthZero to reproduce the file's DO output exactly.
        if depth_zero is None:
            depth_zero = self.settings.get("DepthZero")

        do_pressure_mpa = pressure_mpa
        if depth_zero is not None:
            rho = self.settings["DepAdjRho"]
            do_pressure_mpa -= depth_zero * rho / 101.9716

        do_percent = (G + H * (A / q + B / (raw[7] * q + C))) * (1.0 + E * do_pressure_mpa)

        return {
            "pressure_mpa": pressure_mpa,
            "temperature_c": temperature_c,
            "conductivity_ms_cm": conductivity_ms_cm,
            "ec_25_us_cm": ec_25_us_cm,
            "chlorophyll_fluorescence_ppb": chl_flu_ppb,
            "chlorophyll_a_ug_l": chl_a_ug_l,
            "turbidity_ftu": poly(7, raw[6]),
            "do_saturation_percent": do_percent,
            "do_temperature_c": do_temperature_c,
            "ph": float('nan'),  # Not yet available
            "ph_temperature_c": poly(11, raw[10]),
            "par_umol_m2_s": max(0.0, poly(12, raw[11])),
        }
