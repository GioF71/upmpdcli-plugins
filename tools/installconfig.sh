#!/bin/sh

configfile=${DESTDIR}/etc/upmpdcli.conf
configsource=${MESON_SOURCE_ROOT}/src/upmpdcli.conf-dist

mkdir -p ${DESTDIR}/etc
test -f  "$configfile" || (cp "$configsource" "$configfile" && chmod 600 "$configfile")
