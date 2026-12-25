# Working on a running iOS 6

All of this needs SSH on the iPod (`n0ir install --ssh`, see [installing.md](installing.md)).

```bash
n0ir prepare            # rebuild the changed files after editing the recipe
n0ir ios6 check         # compare the iPod with them; read-only
n0ir ios6 update        # install what differs, then restart the iPod
n0ir ios6 debug         # log backboardd and SpringBoard from the next boot; --off stops it
n0ir ssh -c "dmesg"
```

`update` keeps the first version of each replaced file as `<file>.stock`. It writes a new file and
renames it over the old one, because iOS remembers code signatures per file, and ends by flushing to
storage: entering DFU right after a plain copy has lost changes.

Logs are in `/var/mobile/Library/Logs`: `bb.log` (which drawing was picked and why), `ui_gltest` (the
GPU test), `sb.log` and `sb.crash` (with debug on), `h6isp.log`, `h264enc.log`, `h264dec.log`.

Never delete `/var/Keychains/n0ir_keywrap.key`, and never ask the AES driver for key `0x7d2`: that
one crashes the iPod.

The helper programs are listed in [../tools/README.md](../tools/README.md).
