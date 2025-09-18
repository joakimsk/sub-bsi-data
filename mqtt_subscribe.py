import paho.mqtt.client as mqtt
import os, csv, json
from dotenv import load_dotenv

from doall import PASSWORD

load_dotenv()

HOST = os.getenv("MQTT_HOST", "localhost")
PORT = int(os.getenv("MQTT_PORT", "1883"))
USER = os.getenv("MQTT_USER")
PASS = os.getenv("MQTT_PASS")
VHOST = os.getenv("MQTT_VHOST", "/")
CSV_PATH = os.getenv("CSV_PATH", "messages.csv")

TOPICS = [
    ("sub/compressor/temp_filter", 0),
    ("sub/compressor/temp_exhaust", 0),
    ("sub/compressor/temp_room", 0),
]

HEADERS = ["topic", "value", "ts"]
def ensure_csv(path):
    exists = os.path.exists(path)
    f = open(path, "a", newline="", encoding="utf-8")
    w = csv.writer(f)
    if not exists or os.path.getsize(path) == 0:
        w.writerow(HEADERS); f.flush()
    return f, w

csv_file, csv_writer = ensure_csv(CSV_PATH)


def on_connect(client, userdata, flags, rc):
    print("on_connect rc=", rc)
    if rc == 0:
        client.subscribe(TOPICS)
    else:
        print("Connect failed, rc=", rc)

def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except Exception as e:
        print("Bad JSON:", e, msg.payload)
        return

    # Different keys: t for temp, hum for humidity
    val = payload.get("t") if "t" in payload else payload.get("hum")
    ts  = payload.get("ts")
    csv_writer.writerow([msg.topic, val, ts])
    csv_file.flush()
    print(msg.topic, val, ts)

client = mqtt.Client(client_id="python-monitor", clean_session=False)
client.username_pw_set(USER, PASS)
client.connect(HOST, PORT)
client.on_connect = on_connect
client.on_message = on_message
client.loop_forever()
