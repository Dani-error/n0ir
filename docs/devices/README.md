# Devices

The [list of supported devices](../../README.md#supported-devices) links to a page for each one. That page is the only place that says what
works on the device, what does not, and what to watch out for.

## Which one do I have?

Connect it and run `n0ir info`. It works in normal, recovery and DFU mode. The identifier it shows, such as `iPhone6,1`, is what counts:
two devices sold under one name can have different ones. n0ir refuses to install on a model it does not know.

Each page also lists the model numbers printed on the back of the device.

## What the statuses mean

| Status | Meaning | In the code |
|---|---|---|
| Stable | in daily use | `daily` |
| Beta | installs, with known gaps | `install` |
| Experimental | installed by its developer only, parts are missing; needs `--untested` | `ram` |
| In development | nothing can be started on it yet | `study` |

A status needs proof on the exact model. [CONTRIBUTING.md](../../CONTRIBUTING.md) says which, and how to add a device.

## Will mine be supported?

A device can work if it has an A7 to A10 chip and ran iOS 10. A11 and later cannot run iOS 6, which is 32-bit. Somebody has to own the
device and be willing to erase it.
