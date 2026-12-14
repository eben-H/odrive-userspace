#!/usr/bin/env python3
"""Which firmware is on the GatewayV2? Reads its version text over USB. Reads only.

    python3 scripts/gateway_version.py          list the devices, then read the version text of the gateway
    python3 scripts/gateway_version.py --find   only list the devices; open nothing

Plug a USB cable into the GatewayV2. It starts on USB power alone. The firmware
in this repository shows up as a USB device called "OGWv2" and answers with

    v1.0.0-DEV-960fed36-DEBUG

WHAT IT SENDS: one USB request, vendor request 0xd6, direction "in": the device
answers with its version text. It sends no CAN frame and changes nothing.

CAREFUL: a running GatewayV2 and a Chimera have the same USB identity,
bbaa:ddcc. This script picks the device whose product name is exactly "OGWv2",
checks that name a second time on the opened device, and stops if there is not
exactly one. Tools that do not check the name (rp_cli's rpctl takes the first
bbaa:ddcc device it finds) must not be run while the gateway's USB cable is in
the PC: unplug it again when you have read the version.
"""
import argparse
import ctypes
import glob
import os
import sys

VID, PID, PRODUCT = 0xBBAA, 0xDDCC, "OGWv2"
EXPECTED = "v1.0.0-DEV-960fed36-DEBUG"
REQ_TYPE_VENDOR_IN = 0xC0     # device to host, vendor, device
REQ_VERSION = 0xD6


def usb_devices():
    """Every USB device with the identity bbaa:ddcc, from the kernel's list. Opens nothing."""
    found = []
    for path in sorted(glob.glob("/sys/bus/usb/devices/*/idVendor")):
        d = os.path.dirname(path)

        def read(name):
            try:
                with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if (read("idVendor").lower(), read("idProduct").lower()) == ("%04x" % VID, "%04x" % PID):
            found.append({"bus": int(read("busnum") or 0), "dev": int(read("devnum") or 0), "product": read("product")})
    return found


class DeviceDescriptor(ctypes.Structure):
    _fields_ = [("bLength", ctypes.c_uint8), ("bDescriptorType", ctypes.c_uint8), ("bcdUSB", ctypes.c_uint16),
                ("bDeviceClass", ctypes.c_uint8), ("bDeviceSubClass", ctypes.c_uint8),
                ("bDeviceProtocol", ctypes.c_uint8), ("bMaxPacketSize0", ctypes.c_uint8),
                ("idVendor", ctypes.c_uint16), ("idProduct", ctypes.c_uint16), ("bcdDevice", ctypes.c_uint16),
                ("iManufacturer", ctypes.c_uint8), ("iProduct", ctypes.c_uint8), ("iSerialNumber", ctypes.c_uint8),
                ("bNumConfigurations", ctypes.c_uint8)]


def read_version(bus, dev):
    """Open the device at this bus and address, make sure it calls itself OGWv2, ask for the version text."""
    lib = ctypes.CDLL("libusb-1.0.so.0")
    lib.libusb_get_device_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))]
    lib.libusb_get_device_list.restype = ctypes.c_ssize_t
    lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    lib.libusb_get_bus_number.argtypes = [ctypes.c_void_p]
    lib.libusb_get_device_address.argtypes = [ctypes.c_void_p]
    lib.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.POINTER(DeviceDescriptor)]
    lib.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_close.argtypes = [ctypes.c_void_p]
    lib.libusb_get_string_descriptor_ascii.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_int]
    lib.libusb_control_transfer.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint16,
                                            ctypes.c_uint16, ctypes.c_char_p, ctypes.c_uint16, ctypes.c_uint]
    if lib.libusb_init(None) != 0:
        raise SystemExit("libusb_init failed")
    devlist = ctypes.POINTER(ctypes.c_void_p)()
    n = lib.libusb_get_device_list(None, ctypes.byref(devlist))
    if n < 0:
        raise SystemExit("libusb could not list the USB devices (error %d)" % n)
    handle = None
    try:
        for i in range(n):
            d = devlist[i]
            if (lib.libusb_get_bus_number(d), lib.libusb_get_device_address(d)) != (bus, dev):
                continue
            desc = DeviceDescriptor()
            if lib.libusb_get_device_descriptor(d, ctypes.byref(desc)) != 0:
                raise SystemExit("could not read the device descriptor")
            if (desc.idVendor, desc.idProduct) != (VID, PID):
                raise SystemExit("the device at bus %d device %d is not bbaa:ddcc any more" % (bus, dev))
            handle = ctypes.c_void_p()
            rc = lib.libusb_open(d, ctypes.byref(handle))
            if rc != 0:
                raise SystemExit("could not open the device (libusb error %d). On Linux a udev rule has to give your "
                                 "user access to bbaa:ddcc; see the README." % rc)
            name = ctypes.create_string_buffer(64)
            got = lib.libusb_get_string_descriptor_ascii(handle, desc.iProduct, name, 64)
            product = name.value.decode(errors="replace") if got > 0 else ""
            if product != PRODUCT:
                lib.libusb_close(handle)
                raise SystemExit("the opened device calls itself \"%s\", not \"%s\". Nothing was sent to it." % (product, PRODUCT))
            buf = ctypes.create_string_buffer(64)
            got = lib.libusb_control_transfer(handle, REQ_TYPE_VENDOR_IN, REQ_VERSION, 0, 0, buf, 64, 1000)
            lib.libusb_close(handle)
            if got < 0:
                raise SystemExit("USB request 0xd6 failed, libusb error %d" % got)
            return buf.raw[:got].decode(errors="replace").rstrip("\x00")
    finally:
        lib.libusb_free_device_list(devlist, 1)
    raise SystemExit("the device at bus %d device %d has gone" % (bus, dev))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--find", action="store_true", help="only list the bbaa:ddcc devices; open nothing")
    args = p.parse_args()
    devs = usb_devices()
    if not devs:
        print("no USB device with the identity bbaa:ddcc (no Chimera, no running GatewayV2)")
    for d in devs:
        print("bus %d device %d: product \"%s\"" % (d["bus"], d["dev"], d["product"]))
    if args.find:
        return 0
    gateways = [d for d in devs if d["product"] == PRODUCT]
    if len(gateways) != 1:
        print("need exactly one device called \"%s\", found %d. Is the gateway's USB cable in, and is the gateway "
              "running its application (not in DFU)?" % (PRODUCT, len(gateways)))
        return 2
    text = read_version(gateways[0]["bus"], gateways[0]["dev"])
    print("version text: %s" % text)
    print("this is the firmware of this repository" if text == EXPECTED else
          "NOT the firmware of this repository, which reports %s" % EXPECTED)
    print("Now unplug the gateway's USB cable before you run anything from rp_cli.")
    return 0 if text == EXPECTED else 1


if __name__ == "__main__":
    sys.exit(main())
