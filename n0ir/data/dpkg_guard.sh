#!/bin/bash
# n0ir: stands in front of dpkg, which is dpkg.cydia. Cydia and everything else install through it.
# 1. Two packages are part of the jailbreak and adapted to this kernel. Their own setup programs would put code into
#    launchd (Substrate) and move /Applications to where no library can be loaded (Cydia), so they are left as they are.
# 2. What a package brought is converted before its setup program and its tweaks run.
real=/usr/bin/dpkg.cydia
ours=" cydia mobilesubstrate "
action= debs=() rest=()
for a; do
    case $a in
        -i|--install) action=install; continue ;;
        --unpack) action=unpack ;;
        --configure) action=configure ;;
        -r|--remove|-P|--purge) action=remove ;;
        *.deb) debs+=("$a"); [[ $action == install ]] && continue ;;
    esac
    rest+=("$a")
done
refuse() {
    echo "n0ir: $1 is part of the jailbreak and set up for this device, so it stays as it is. Nothing was changed." >&2
    echo "n0ir: To start once without tweaks: n0ir boot --no-tweaks. To remove it all: n0ir jailbreak --remove." >&2
    exit 2
}
convert() { /usr/libexec/n0ir_tweakfix >/dev/null 2>&1; }

names=()
case $action in
    install|unpack)
        for a in "${debs[@]}"; do
            n=$(dpkg-deb -f "$a" Package 2>/dev/null)
            [[ $n && $ours == *" $n "* ]] && refuse "$n"
            names+=("$n")
        done ;;
    remove)
        for a in "${rest[@]}"; do [[ $ours == *" ${a%%:*} "* ]] && refuse "${a%%:*}"; done ;;
    configure) convert ;;
    *) exec "$real" "$@" ;;
esac
if [[ $action != install || ${#debs[@]} == 0 ]]; then
    "$real" "$@"; rc=$?
    [[ $action == remove ]] || convert
    exit $rc
fi
# In two steps, to convert in between.
"$real" "${rest[@]}" --unpack "${debs[@]}" || exit
convert
"$real" "${rest[@]}" --configure "${names[@]}"
