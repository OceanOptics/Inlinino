from pyqtgraph.Qt import QtCore


class InstrumentSignals(QtCore.QObject):
    status_update = QtCore.pyqtSignal()
    packet_received = QtCore.pyqtSignal()
    packet_corrupted = QtCore.pyqtSignal()
    packet_logged = QtCore.pyqtSignal()
    new_ts_data = QtCore.pyqtSignal([object, float], [object, float, bool])
    set_spectrum_plot = QtCore.pyqtSignal()
    new_spectrum_data = QtCore.pyqtSignal(list)
    new_aux_data = QtCore.pyqtSignal(list)
    new_meta_data = QtCore.pyqtSignal(list)
    alarm = QtCore.pyqtSignal(bool)
    alarm_custom = QtCore.pyqtSignal(str, str)
    set_widget_select_channel = QtCore.pyqtSignal()


class HyperNavSignals(InstrumentSignals):
    toggle_command_mode = QtCore.pyqtSignal(bool)
    new_frame = QtCore.pyqtSignal(object)
    cfg_update = QtCore.pyqtSignal(str)
    cmd_list = QtCore.pyqtSignal()
    cmd_dump = QtCore.pyqtSignal(int)
    warning = QtCore.pyqtSignal([str], [str, str], [str, str, str])
    alarm = None  # Disable data timeout


class InterfaceSignals(QtCore.QObject):
    read = QtCore.pyqtSignal(bytes)
    write = QtCore.pyqtSignal(bytes)
