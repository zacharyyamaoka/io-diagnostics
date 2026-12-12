#!/usr/bin/env bash
# prove_component_viewers.sh <out dir>
#
# End to end, no hardware: a component's row in RobotDx opens THAT component's view in its own like_keras deployment's data
# recorder (like_keras A87; io_diagnostics/component_viewers.py).
#  1. the device-free deployment of F1's fdcanusb (tests/fixtures/plugins-component/recorded_owner.py) runs under the device's
#     name with `lk run ... --record rerun,foxglove`, robot_component_viz's views named by a private record.toml;
#  2. its datasheet is read with like_keras' own client (the oracle): the Rerun web URL, the Foxglove ws, the layout files;
#  3. tests/test_dx_component_viewers.js: the fixture host F1 on its own port, the real dx page in headless Chrome, both buttons
#     measured on the adapter's row and CAN 1's;
#  4. Rerun: its web viewer in Chrome on a private Xvfb (never :0), a screenshot on the first tab and one after clicking can1's;
#  5. Foxglove: a raw foxglove.sdk.v1 client lists the channels and reads one message of can1's state.
# Everything started here is stopped by its pid. LK_BIN: an `lk` with A87 and the rerun + foxglove extras.
set -u
OUT=${1:?out dir}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
LK_BIN=${LK_BIN:-/home/bam/like_keras/.venv/bin/lk}
LK_PY=$(dirname "$LK_BIN")/python
RCV=${RCV:-/home/bam/robot_component_viz/src}
DISPLAY_NO=${DISPLAY_NO:-:149}
CAN1_XY=${CAN1_XY:-175,50}   # the "can1 (servo)" tab in a 1600x1000 window (second component tab)
NAME=usb:0483:5740:272813EF   # F1's fdcanusb in port 1-3 (tests/entity_harness.js ADAPTER), as launcher.device_name writes it
mkdir -p "$OUT"
RT=$(mktemp -d /tmp/cvp.XXXX)   # WHY /tmp: AF_UNIX socket paths stop at 108 bytes
mkdir -p "$RT/like_keras" "$RT/config/like_keras" "$RT/state"
cat > "$RT/config/like_keras/record.toml" <<EOF
rerun_views = "robot_component_viz.rerun:recorder_views"
foxglove_layouts = "robot_component_viz.foxglove:recorder_layouts"
pythonpath = ["$RCV"]
EOF
PIDS=()
stop_all() { for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null; done; sleep 2; for pid in "${PIDS[@]}"; do kill -9 "$pid" 2>/dev/null; done
             echo "stopped pids: ${PIDS[*]}"; }
trap stop_all EXIT

# 1. the deployment, started with its recorder
( cd "$ROOT/tests/fixtures/plugins-component" && exec env -u VIRTUAL_ENV XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$RT/config" \
    XDG_STATE_HOME="$RT/state" PYTHONPATH=. "$LK_BIN" run recorded_owner:deployment --name "$NAME" --record rerun,foxglove ) \
  > "$OUT/deployment.log" 2>&1 & PIDS+=($!)
until grep -q '"state": "running"' "$OUT/deployment.log" 2>/dev/null; do
  sleep 0.5; kill -0 "${PIDS[0]}" 2>/dev/null || { cat "$OUT/deployment.log"; exit 1; }
done
XDG_RUNTIME_DIR="$RT" "$LK_BIN" ls "unix:$RT/like_keras/$NAME.sock" | tee "$OUT/lk-ls.txt"

# 2. the oracle: what the deployment itself says
"$LK_PY" - "unix:$RT/like_keras/$NAME.sock" "$OUT/expect.json" <<'PY'
import importlib, json, sys
attach = importlib.import_module("like_keras.attach")
_, sheet, connection = attach.request(sys.argv[1]); connection.close()
by = {b["kind"]: b for b in sheet["recorder"]["backends"]}
json.dump({"web": by["rerun"]["web"], "grpc": by["rerun"]["grpc"], "tabs": by["rerun"]["tabs"], "ws": by["foxglove"]["ws"],
           "layouts": by["foxglove"]["layouts"], "recorder": sheet["recorder"]}, open(sys.argv[2], "w"), indent=1)
PY
cat "$OUT/expect.json"

# 3. RobotDx on its own port, the real dx page
CV_RUNTIME="$RT" CV_EXPECT="$OUT/expect.json" CV_OUT="$OUT" /usr/bin/node "$ROOT/tests/test_dx_component_viewers.js" | tee "$OUT/robotdx.txt"
DX=${PIPESTATUS[0]}

# 4. Rerun's web viewer on a private display
WEB=$("$LK_PY" -c "import json,sys; print(json.load(open(sys.argv[1]))['web'])" "$OUT/expect.json")
Xvfb "$DISPLAY_NO" -screen 0 1600x1000x24 -nolisten tcp > "$RT/xvfb.log" 2>&1 & PIDS+=($!)
sleep 1
DISPLAY=$DISPLAY_NO google-chrome --user-data-dir="$RT/chrome" --no-first-run --no-default-browser-check --disable-extensions \
  --window-position=0,0 --window-size=1600,1000 --use-angle=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist \
  --app="$WEB" > "$RT/chrome.log" 2>&1 & PIDS+=($!)
sleep "${WAIT:-25}"
shot() { ffmpeg -loglevel error -y -f x11grab -video_size 1600x1000 -i "$DISPLAY_NO" -frames:v 1 "$OUT/$1.png"; echo "wrote $OUT/$1.png"; }
shot rerun-self
DISPLAY=$DISPLAY_NO xdotool mousemove "${CAN1_XY%,*}" "${CAN1_XY#*,}" click 1 2>/dev/null || true
sleep 6
shot rerun-can1

# 5. a raw Foxglove client
"$LK_PY" - "$("$LK_PY" -c "import json,sys; print(json.load(open(sys.argv[1]))['ws'])" "$OUT/expect.json")" "$OUT/foxglove.json" <<'PY'
import json, struct, sys, time, websocket
url, out = sys.argv[1], sys.argv[2]
client = websocket.create_connection(url, subprotocols=["foxglove.sdk.v1", "foxglove.websocket.v1"], timeout=1)
channels, got, deadline = {}, None, time.time() + 15
while time.time() < deadline and got is None:
    try:
        frame = client.recv()
    except websocket.WebSocketTimeoutException:
        continue
    if isinstance(frame, str):
        message = json.loads(frame)
        if message.get("op") == "advertise":
            channels.update({c["topic"]: {"id": c["id"], "schema": c["schemaName"]} for c in message["channels"]})
            topic = next((t for t in channels if t.endswith("can1.current_state")), None)
            if topic:
                client.send(json.dumps({"op": "subscribe", "subscriptions": [{"id": 1, "channelId": channels[topic]["id"]}]}))
    elif frame and frame[0] == 1:  # MessageData: op, subscription id u32, log time u64, payload
        got = json.loads(frame[1 + 4 + 8:])
json.dump({"channels": channels, "can1_state": got}, open(out, "w"), indent=1, default=str)
client.close()
print(f"foxglove: {len(channels)} channels; can1 state {'read' if got else 'NOT read'}")
sys.exit(0 if got else 1)
PY
FX=$?
echo "robotdx exit $DX, foxglove exit $FX"
exit $(( DX || FX ))
