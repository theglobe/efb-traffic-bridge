#!/bin/bash
# Runs the ADS-B decoder on the RTL-SDR dongle. Beast output on 127.0.0.1:30005 only.
GAIN=${DECODER_GAIN:--10}          # -10 = tuner auto gain, or a value in dB such as 40.2
WANT=${DECODER:-auto}
if [ "$WANT" = auto ]; then
    WANT=$(cat /etc/adsb-gdl90.decoder 2>/dev/null || echo readsb)
fi
case "$WANT" in
    readsb)
        exec /usr/bin/readsb --device-type rtlsdr --gain "$GAIN" --net \
            --net-bind-address 127.0.0.1 --net-bo-port 30005 --quiet
        ;;
    dump1090-mutability|dump1090)
        exec /usr/bin/dump1090-mutability --gain "$GAIN" --fix --net \
            --net-bind-address 127.0.0.1 --net-bo-port 30005 --net-http-port 0 --quiet
        ;;
    *)
        echo "Unknown DECODER '$WANT'" >&2
        exit 2
        ;;
esac
