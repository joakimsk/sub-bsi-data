import pandas as pd
import os

from detect_compressor_run import detect_compressor_cycles, plot_cycles

def load_dfs_from_csv(input_dir="sensor_split"):
    dfs = {}
    for fname in os.listdir(input_dir):
        if fname.endswith(".csv"):
            topic = fname.replace("_", "/").replace(".csv", "")
            path = os.path.join(input_dir, fname)
            df = pd.read_csv(path, parse_dates=["timestamp"])
            dfs[topic] = df
    return dfs

# Example usage:
dfs_loaded = load_dfs_from_csv("sensor_split")
print("Loaded topics:")
for k in sorted(dfs_loaded.keys()):
    print(" -", k)


#for topic, df in dfs_loaded.items():
#    print("Running cycle detection on:", topic)
#    result = detect_compressor_cycles(df, time_col="timestamp", temp_col="value")

plot_cycles(dfs_loaded.get("sub/compressor/exhaust/temp/celsius"), time_col="timestamp", temp_col="value", tz_label="Europe/Oslo")