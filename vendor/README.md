# vendor

Other projects that n0ir builds or installs. All folders except `ssh/` are git submodules on a fixed commit.

| Folder | For |
|---|---|
| `gaster` | checkm8, decrypting Apple's boot images |
| `img4lib` | writing boot images |
| `iBoot64Patcher`, `libgeneral`, `libinsn`, `libpatchfinder` | patching iBSS and iBEC |
| `x264` | recording video |
| `ssh/` | OpenSSH 6.7p1 and OpenSSL 0.9.8zg for armv7, unchanged from `apt.saurik.com` |

`n0ir/data/ipod_tools.tar.xz` contains programs built from `x264` and from FFmpeg 6.1.6 (<https://ffmpeg.org/releases/ffmpeg-6.1.6.tar.xz>),
unchanged. The build scripts are in `tools/media/`.

To get the submodules after a plain `git clone`:

```bash
git submodule update --init --recursive
```
