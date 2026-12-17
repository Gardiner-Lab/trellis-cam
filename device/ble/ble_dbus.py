"""BlueZ D-Bus glue for the Trellis BLE hotspot toggle.

Only imported on the Pi (needs python3-dbus + python3-gi from apt). All decisions live
in ble_logic.Controller; this module just exposes them as a GATT service.

BlueZ APIs used (all stable, non-experimental in BlueZ 5.66 / Bookworm):
  org.bluez.GattManager1.RegisterApplication(o app, a{sv} opts)
  org.bluez.LEAdvertisingManager1.RegisterAdvertisement(o adv, a{sv} opts)
  org.freedesktop.DBus.ObjectManager.GetManagedObjects  (implemented by us at APP_PATH)
  org.bluez.GattCharacteristic1.ReadValue/WriteValue/StartNotify/StopNotify (implemented)
  org.freedesktop.DBus.Properties.PropertiesChanged("org.bluez.GattCharacteristic1",
        {"Value": ay}, [])  -> BlueZ turns this into an ATT notification
  org.bluez.AgentManager1.RegisterAgent (only when encryption = yes)
"""

from __future__ import annotations

import logging
import signal
import sys

import dbus
import dbus.exceptions
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

import ble_logic as L
import ble_photo as P

log = logging.getLogger("trellis-ble")

BLUEZ = "org.bluez"
ADAPTER_IFACE = "org.bluez.Adapter1"
DEVICE_IFACE = "org.bluez.Device1"
GATT_MANAGER_IFACE = "org.bluez.GattManager1"
LE_ADV_MANAGER_IFACE = "org.bluez.LEAdvertisingManager1"
GATT_SERVICE_IFACE = "org.bluez.GattService1"
GATT_CHRC_IFACE = "org.bluez.GattCharacteristic1"
GATT_DESC_IFACE = "org.bluez.GattDescriptor1"
LE_ADV_IFACE = "org.bluez.LEAdvertisement1"
AGENT_IFACE = "org.bluez.Agent1"
AGENT_MANAGER_IFACE = "org.bluez.AgentManager1"
DBUS_OM_IFACE = "org.freedesktop.DBus.ObjectManager"
DBUS_PROP_IFACE = "org.freedesktop.DBus.Properties"

APP_PATH = "/org/trellis/ble"
ADV_PATH = APP_PATH + "/advertisement0"
AGENT_PATH = APP_PATH + "/agent"


# --------------------------------------------------------------------------- errors
# BlueZ maps these D-Bus error names to ATT error codes in the response to the client.


class InvalidArgsException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.freedesktop.DBus.Error.InvalidArgs"


class NotSupportedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotSupported"


class NotPermittedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotPermitted"


class NotAuthorizedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotAuthorized"


class InvalidValueLengthException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.InvalidValueLength"


class InvalidOffsetException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.InvalidOffset"


class InProgressException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.InProgress"


class FailedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.Failed"


class RejectedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


ERROR_FOR_KIND = {
    L.CommandError.FORMAT: InvalidValueLengthException,
    L.CommandError.PIN: NotAuthorizedException,
    L.CommandError.LOCKED: NotPermittedException,
    L.CommandError.BUSY: InProgressException,
}


def _bytes_array(data: bytes) -> dbus.Array:
    return dbus.Array([dbus.Byte(b) for b in data], signature="y")


def _device_of(options):
    """BlueZ passes the connection's device object path in ReadValue/WriteValue options."""
    dev = options.get("device") if options else None
    return str(dev) if dev else None


def _slice_for_offset(data: bytes, options) -> bytes:
    offset = int(options.get("offset", 0)) if options else 0
    if offset > len(data):
        raise InvalidOffsetException("offset beyond value")
    return data[offset:]


# --------------------------------------------------------------------------- GATT objects


class Application(dbus.service.Object):
    def __init__(self, bus):
        self.path = APP_PATH
        self.services = []
        super().__init__(bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_service(self, service):
        self.services.append(service)

    @dbus.service.method(DBUS_OM_IFACE, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        resp = {}
        for svc in self.services:
            resp[svc.get_path()] = svc.get_properties()
            for chrc in svc.characteristics:
                resp[chrc.get_path()] = chrc.get_properties()
                for desc in chrc.descriptors:
                    resp[desc.get_path()] = desc.get_properties()
        return resp


class Service(dbus.service.Object):
    def __init__(self, bus, index, uuid, primary=True):
        self.path = f"{APP_PATH}/service{index}"
        self.bus = bus
        self.uuid = uuid
        self.primary = primary
        self.characteristics = []
        super().__init__(bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_characteristic(self, chrc):
        self.characteristics.append(chrc)

    def get_properties(self):
        return {
            GATT_SERVICE_IFACE: {
                "UUID": self.uuid,
                "Primary": dbus.Boolean(self.primary),
                "Characteristics": dbus.Array([c.get_path() for c in self.characteristics], signature="o"),
            }
        }

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_SERVICE_IFACE:
            raise InvalidArgsException()
        return self.get_properties()[GATT_SERVICE_IFACE]


class Characteristic(dbus.service.Object):
    """Generic characteristic backed by callables.

    read_fn() -> bytes; write_fn(bytes) -> None (may raise DBusException).
    With ``with_options=True`` they get the connection too: read_fn(device, mtu) and
    write_fn(bytes, device), ``device`` being the BlueZ device path (or None) and ``mtu`` the
    negotiated ATT MTU (or None); notifications then use read_fn(None, None).
    """

    def __init__(self, bus, index, uuid, flags, service, description, read_fn=None, write_fn=None,
                 with_options=False):
        self.path = f"{service.path}/char{index}"
        self.bus = bus
        self.uuid = uuid
        self.flags = flags
        self.service = service
        self.read_fn = read_fn
        self.write_fn = write_fn
        self.with_options = with_options
        self.notifying = False
        self.descriptors = []
        super().__init__(bus, self.path)
        self.descriptors.append(UserDescription(bus, 0, self, description))
        self._cache = {}  # device path -> value snapshot for long reads
        self._last_notified = None

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def get_properties(self):
        return {
            GATT_CHRC_IFACE: {
                "Service": self.service.get_path(),
                "UUID": self.uuid,
                "Flags": dbus.Array(self.flags, signature="s"),
                "Descriptors": dbus.Array([d.get_path() for d in self.descriptors], signature="o"),
            }
        }

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_CHRC_IFACE:
            raise InvalidArgsException()
        return self.get_properties()[GATT_CHRC_IFACE]

    @dbus.service.method(GATT_CHRC_IFACE, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        if self.read_fn is None:
            raise NotPermittedException("not readable")
        # Long reads arrive as several ReadValue calls with increasing "offset"; serve
        # them all from one snapshot (per connection) so the client never sees a torn value.
        device = _device_of(options)
        if int(options.get("offset", 0)) == 0 or device not in self._cache:
            if self.with_options:
                try:
                    value = self.read_fn(device, options.get("mtu"))
                except P.PhotoAuthError as exc:
                    raise NotAuthorizedException(str(exc))
            else:
                value = self.read_fn()
            if len(self._cache) > 16:  # stale entries of gone connections
                self._cache.clear()
            self._cache[device] = value
        return _bytes_array(_slice_for_offset(self._cache[device], options))

    @dbus.service.method(GATT_CHRC_IFACE, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        if self.write_fn is None:
            raise NotPermittedException("not writable")
        if int(options.get("offset", 0)) != 0:
            raise InvalidOffsetException("offset writes not supported")
        if self.with_options:
            self.write_fn(L.to_bytes(value), _device_of(options))
        else:
            self.write_fn(L.to_bytes(value))

    @dbus.service.method(GATT_CHRC_IFACE)
    def StartNotify(self):
        self.notifying = True
        self._last_notified = None

    @dbus.service.method(GATT_CHRC_IFACE)
    def StopNotify(self):
        self.notifying = False

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    def notify(self):
        if not self.notifying or self.read_fn is None:
            return
        value = self.read_fn(None, None) if self.with_options else self.read_fn()
        if value == self._last_notified:
            return  # don't wake the phone's radio for an unchanged value
        self._last_notified = value
        # NOTE: notifications are truncated by BlueZ to ATT_MTU-3 bytes. Clients should
        # treat a Status notification as "changed" and re-read it (long read) for the full JSON.
        self.PropertiesChanged(GATT_CHRC_IFACE, {"Value": _bytes_array(value)}, dbus.Array([], signature="s"))


class UserDescription(dbus.service.Object):
    """0x2901 Characteristic User Description, so nRF Connect shows readable names."""

    UUID = "2901"

    def __init__(self, bus, index, chrc, text):
        self.path = f"{chrc.path}/desc{index}"
        self.chrc = chrc
        self.value = text.encode("utf-8")
        super().__init__(bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def get_properties(self):
        return {
            GATT_DESC_IFACE: {
                "Characteristic": self.chrc.get_path(),
                "UUID": self.UUID,
                "Flags": dbus.Array(["read"], signature="s"),
            }
        }

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_DESC_IFACE:
            raise InvalidArgsException()
        return self.get_properties()[GATT_DESC_IFACE]

    @dbus.service.method(GATT_DESC_IFACE, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        return _bytes_array(_slice_for_offset(self.value, options))


class Advertisement(dbus.service.Object):
    def __init__(self, bus, local_name=None):
        self.path = ADV_PATH
        self.local_name = local_name
        super().__init__(bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def get_properties(self):
        props = {
            "Type": "peripheral",
            "ServiceUUIDs": dbus.Array([L.SERVICE_UUID], signature="s"),
            # Sets the LE General Discoverable flag (iOS lists such devices reliably).
            # Older BlueZ without this property ignores it.
            "Discoverable": dbus.Boolean(True),
        }
        if self.local_name:
            # 31-byte legacy adv: flags(3) + 128-bit UUID(18) leaves 10 bytes, so BlueZ
            # emits a *shortened* name (~8 chars). The full name is the GAP Device Name
            # (adapter Alias), visible after connecting.
            props["LocalName"] = dbus.String(self.local_name)
        return {LE_ADV_IFACE: props}

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != LE_ADV_IFACE:
            raise InvalidArgsException()
        return self.get_properties()[LE_ADV_IFACE]

    @dbus.service.method(LE_ADV_IFACE, in_signature="", out_signature="")
    def Release(self):
        log.info("advertisement released by BlueZ")


class JustWorksAgent(dbus.service.Object):
    """NoInputNoOutput pairing agent: accepts every Just Works pairing request.

    Only registered with ``encryption = yes``. It provides link encryption, NOT
    authentication - the PIN in the payload is still the access control.
    """

    def __init__(self, bus):
        super().__init__(bus, AGENT_PATH)

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Release(self):
        pass

    @dbus.service.method(AGENT_IFACE, in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        return

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        raise RejectedException("no input")

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        raise RejectedException("no input")

    @dbus.service.method(AGENT_IFACE, in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        pass

    @dbus.service.method(AGENT_IFACE, in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode):
        pass

    @dbus.service.method(AGENT_IFACE, in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        return

    @dbus.service.method(AGENT_IFACE, in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        return

    @dbus.service.method(AGENT_IFACE, in_signature="", out_signature="")
    def Cancel(self):
        pass


# --------------------------------------------------------------------------- daemon


def find_adapter(bus, preferred="hci0"):
    om = dbus.Interface(bus.get_object(BLUEZ, "/"), DBUS_OM_IFACE)
    candidates = []
    for path, ifaces in om.GetManagedObjects().items():
        if GATT_MANAGER_IFACE in ifaces and LE_ADV_MANAGER_IFACE in ifaces:
            candidates.append(str(path))
    if not candidates:
        return None
    for path in candidates:
        if path.endswith("/" + preferred):
            return path
    return sorted(candidates)[0]


class BleDaemon:
    def __init__(self, cfg: L.BleConfig):
        self.cfg = cfg
        self.exit_code = 0
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        if hasattr(dbus.mainloop.glib, "threads_init"):
            dbus.mainloop.glib.threads_init()
        self.bus = dbus.SystemBus()
        self.loop = GLib.MainLoop()
        self.chars = {}
        self.controller = L.build_controller(cfg, on_change=self._on_change_any_thread)
        self.worker = L.Worker(self.controller, cfg.poll_seconds)
        self.adapter_path = None
        self.adv = None
        self.adv_registered = False
        self._bluez_seen = False

    # ---- change notifications (worker thread -> main loop)
    def _on_change_any_thread(self, what):
        GLib.idle_add(self._notify, what)

    def _notify(self, what):
        # "alert" (storage alert appeared / changed level / cleared) is a Status notification.
        chrc = self.chars.get("status" if what == "alert" else what)
        if chrc is not None:
            try:
                chrc.notify()
            except Exception:
                log.exception("notify failed")
        return False  # one-shot idle callback

    # ---- write handlers (main thread)
    def _write_hotspot(self, data: bytes, device=None):
        try:
            cmd = self.controller.authorize(data, device=device)
        except L.CommandError as exc:
            log.warning("rejected write: %s", exc.message)
            raise ERROR_FOR_KIND.get(exc.kind, FailedException)(exc.message)
        if cmd == L.AUTH_COMMAND:
            log.info("photo session opened for %s", device or "?")
            self.worker.submit(L.PHOTO_JOB)
            return
        log.info("accepted command %s", cmd)
        self.worker.submit(cmd)

    def _read_photo_info(self, device, mtu):
        return self.controller.photo.info_bytes(device, mtu)

    def _read_photo_data(self, device, mtu):
        return self.controller.photo.chunk(device or "", mtu)  # PhotoAuthError -> NotAuthorized

    def _write_photo_offset(self, data: bytes, device=None):
        try:
            self.controller.photo.set_offset(device or "", data)
        except P.PhotoAuthError as exc:
            raise NotAuthorizedException(str(exc))
        except P.PhotoOffsetError as exc:
            raise InvalidValueLengthException(str(exc))

    # ---- setup
    def _build_app(self):
        enc = self.cfg.encryption
        rd = "encrypt-read" if enc else "read"
        wr = "encrypt-write" if enc else "write"
        app = Application(self.bus)
        svc = Service(self.bus, 0, L.SERVICE_UUID)
        c = self.controller
        hotspot = Characteristic(
            self.bus, 0, L.HOTSPOT_CHAR_UUID, [rd, wr, "notify"], svc,
            "Hotspot: on/off; write <PIN>:on|off|toggle (or <PIN>:auth for the photo)",
            read_fn=lambda device, mtu: c.state_bytes(), write_fn=self._write_hotspot, with_options=True,
        )
        status = Characteristic(
            self.bus, 1, L.STATUS_CHAR_UUID, [rd, "notify"], svc,
            "Status JSON", read_fn=c.status_bytes,
        )
        result = Characteristic(
            self.bus, 2, L.RESULT_CHAR_UUID, [rd, "notify"], svc,
            "Last command result", read_fn=c.result_bytes,
        )
        photo_info = Characteristic(
            self.bus, 3, L.PHOTO_INFO_CHAR_UUID, [rd, "notify"], svc,
            "Latest photo info JSON", read_fn=self._read_photo_info, with_options=True,
        )
        photo_data = Characteristic(
            self.bus, 4, L.PHOTO_DATA_CHAR_UUID, [rd, wr], svc,
            "Latest photo data: write offset, read chunks", read_fn=self._read_photo_data,
            write_fn=self._write_photo_offset, with_options=True,
        )
        for ch in (hotspot, status, result, photo_info, photo_data):
            svc.add_characteristic(ch)
        app.add_service(svc)
        self.chars = {"state": hotspot, "status": status, "result": result, "photo": photo_info}
        return app

    def _adapter_props(self):
        return dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), DBUS_PROP_IFACE)

    def _setup_adapter(self):
        props = self._adapter_props()
        if not props.Get(ADAPTER_IFACE, "Powered"):
            log.info("powering on %s", self.adapter_path)
            props.Set(ADAPTER_IFACE, "Powered", dbus.Boolean(True))
        if self.cfg.set_alias:
            props.Set(ADAPTER_IFACE, "Alias", dbus.String(self.cfg.advertised_name))
        if self.cfg.encryption:
            props.Set(ADAPTER_IFACE, "Pairable", dbus.Boolean(True))
            props.Set(ADAPTER_IFACE, "PairableTimeout", dbus.UInt32(0))
            self.agent = JustWorksAgent(self.bus)
            mgr = dbus.Interface(self.bus.get_object(BLUEZ, "/org/bluez"), AGENT_MANAGER_IFACE)
            mgr.RegisterAgent(AGENT_PATH, "NoInputNoOutput")
            mgr.RequestDefaultAgent(AGENT_PATH)
            log.info("Just Works pairing agent registered (encryption = yes)")

    def _register_adv(self, with_name=True):
        mgr = dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), LE_ADV_MANAGER_IFACE)
        if self.adv is None:
            self.adv = Advertisement(self.bus, self.cfg.advertised_name if with_name else None)
        else:
            self.adv.local_name = self.cfg.advertised_name if with_name else None

        def ok():
            self.adv_registered = True
            log.info("advertising as %r, service %s", self.adv.local_name, L.SERVICE_UUID)

        def err(e):
            self.adv_registered = False
            if with_name:
                log.warning("RegisterAdvertisement failed (%s); retrying without LocalName", e)
                GLib.idle_add(lambda: self._register_adv(with_name=False) and False)
            else:
                log.error("RegisterAdvertisement failed: %s", e)
                self._fatal()

        mgr.RegisterAdvertisement(self.adv.get_path(), {}, reply_handler=ok, error_handler=err)

    def _readvertise(self):
        """After a central disconnects, make sure we are advertising again."""
        mgr = dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), LE_ADV_MANAGER_IFACE)
        try:
            mgr.UnregisterAdvertisement(self.adv.get_path())
        except dbus.exceptions.DBusException:
            pass
        self._register_adv(with_name=self.adv.local_name is not None)
        return False

    def _on_device_props(self, interface, changed, invalidated, path=None):
        if interface != DEVICE_IFACE or "Connected" not in changed:
            return
        if not path or not str(path).startswith(self.adapter_path + "/"):
            return
        if bool(changed["Connected"]):
            log.info("central connected: %s", path)
        else:
            log.info("central disconnected: %s", path)
            self.controller.photo.forget(str(path))
            GLib.timeout_add(500, self._readvertise)

    def _on_bluez_owner(self, owner):
        if owner:
            self._bluez_seen = True
        elif self._bluez_seen:
            log.error("bluetoothd went away; exiting so systemd restarts us")
            self._fatal()

    def _fatal(self):
        self.exit_code = 1
        self.loop.quit()

    def run(self) -> int:
        self.bus.watch_name_owner(BLUEZ, self._on_bluez_owner)
        self.adapter_path = find_adapter(self.bus, self.cfg.adapter)
        if not self.adapter_path:
            log.error("no BLE adapter with GattManager1 + LEAdvertisingManager1 found")
            return 1
        log.info("using adapter %s", self.adapter_path)
        self._setup_adapter()

        # First state snapshot before anyone can read it.
        try:
            self.controller.poll()
        except Exception:
            log.exception("initial poll failed")

        app = self._build_app()
        gatt = dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), GATT_MANAGER_IFACE)

        def app_ok():
            log.info("GATT application registered")

        def app_err(e):
            log.error("RegisterApplication failed: %s", e)
            self._fatal()

        gatt.RegisterApplication(app.get_path(), {}, reply_handler=app_ok, error_handler=app_err)
        self._register_adv()

        self.bus.add_signal_receiver(
            self._on_device_props,
            dbus_interface=DBUS_PROP_IFACE,
            signal_name="PropertiesChanged",
            bus_name=BLUEZ,
            path_keyword="path",
        )

        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._on_signal)

        self.worker.start()
        try:
            self.loop.run()
        finally:
            self.worker.stop()
            for call in (
                lambda: dbus.Interface(self.bus.get_object(BLUEZ, self.adapter_path), LE_ADV_MANAGER_IFACE)
                .UnregisterAdvertisement(self.adv.get_path()),
                lambda: gatt.UnregisterApplication(app.get_path()),
            ):
                try:
                    call()
                except Exception:
                    pass
        return self.exit_code

    def _on_signal(self):
        log.info("signal received, shutting down")
        self.loop.quit()
        return False


def run(cfg: L.BleConfig) -> int:
    return BleDaemon(cfg).run()


if __name__ == "__main__":  # pragma: no cover
    sys.exit("run trellis_ble.py instead")
