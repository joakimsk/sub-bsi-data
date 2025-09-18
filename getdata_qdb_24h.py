import psycopg as pg
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from zoneinfo import ZoneInfo
import os
from dotenv import load_dotenv

load_dotenv()

DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = os.environ.get("DB_PORT", "8812")
DB_NAME = os.environ.get("DB_NAME", "qdb")

conn_str = f"user={DB_USER} password={DB_PASS} host={DB_HOST} port={DB_PORT} dbname={DB_NAME}"

output_dir = "sensor_split"
os.makedirs(output_dir, exist_ok=True)

tz = "Europe/Oslo"

def add_time_grids(ax, start=None, end=None, tz=tz):
    tz = ZoneInfo(tz)
    # 1) Major grid: daily (midnight)
    ax.xaxis.set_major_locator(mdates.DayLocator(tz=tz))  # at 00:00 each day
    ax.grid(True, which='major', axis='x', linestyle='-', linewidth=1.2, color='black', alpha=0.25)
    
    # 2) Minor grid: every 6 hours
    ax.xaxis.set_minor_locator(mdates.HourLocator(byhour=[0, 6, 12, 18], tz=tz))
    ax.grid(True, which='minor', axis='x', linestyle='-', linewidth=0.9, color='tab:blue', alpha=0.25)
    
    # 3) Hourly dotted lines (excluding 0,6,12,18 so styles don't clash)
    # Determine visible range if not provided
    if start is None or end is None:
        # Convert current x-limits to datetimes
        x0, x1 = ax.get_xlim()
        
        start = mdates.num2date(x0).astimezone(tz)
        end   = mdates.num2date(x1).astimezone(tz)

        start = start.replace(minute=0, second=0, microsecond=0)
        end   = end.replace(minute=0, second=0, microsecond=0)
        if end < start:
            start, end = end, start

        print(x0, x1)
        print(start, end)

    # Build an hourly range
    hrs = pd.date_range(start=start, end=end, freq='H', tz=tz)
    special = {0, 6, 12, 18}
    hourly_plain = [h for h in hrs if h.hour not in special]

    # Draw dotted verticals underneath data
    ax.vlines(hourly_plain, *ax.get_ylim(), linestyles=':', colors='grey', linewidth=0.6, alpha=0.4, zorder=0)

    # Optional: pretty formatter (e.g., "17. Oct" or time on zoom)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d. %b", tz=tz))

def safe_plot(ax, df: pd.DataFrame, xcol: str, ycol: str, label: str,
              clip_lower=None, clip_upper=None, **kwargs):
    """
    Plot a DataFrame only if it exists and is non-empty.
    Optionally clip the y-values before plotting.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The axes to plot on.
    df : pd.DataFrame | None
        The DataFrame (can be None).
    xcol : str
        Column name for x-axis.
    ycol : str
        Column name for y-axis.
    label : str
        Label for the plot.
    clip_lower : float | None
        Minimum value for y (clip below this).
    clip_upper : float | None
        Maximum value for y (clip above this).
    kwargs : dict
        Extra keyword arguments passed to ax.plot().
    """
    if df is not None and not df.empty:
        y = df[ycol]
        if clip_lower is not None or clip_upper is not None:
            y = y.clip(lower=clip_lower, upper=clip_upper)
        ax.plot(df[xcol], y, label=label, **kwargs)

def build_questdb_query(window: str, tz: str = "Europe/Oslo", extra_cols=None, exclude_cols=None) -> tuple[str, tuple]:
    unit_map = {
        "m": "n",   # QuestDB interval unit for minutes is 'n'
        "h": "h",   # hours
        "d": "d",   # days
    }
    unit = window[-1].lower()
    if unit not in unit_map:
        raise ValueError(f"Invalid window unit '{unit}', use m/h/d")

    # parse numeric value
    try:
        value = int(window[:-1])
    except ValueError:
        raise ValueError(f"Invalid window format '{window}', expected number+unit (e.g. '6h')")

    col_exprs = cols_for_query + extra_cols

    sql = f"""
    SELECT
        {", ".join(col_exprs)}
    FROM mqtt_external_compressor_sensors
    WHERE timestamp
    BETWEEN dateadd('{unit_map[unit]}', -{value}, now()) AND now()
    SAMPLE BY 1m;
    """

    return sql, (tz, value)

conn = pg.connect(conn_str, autocommit=True)

# Query information_schema for column names
with conn.cursor() as cur:
    cur.execute("""
        SELECT column_name
        FROM information_schema.columns
        WHERE table_name = 'mqtt_external_compressor_sensors'
        ORDER BY ordinal_position;
    """)
    columns = [row[0] for row in cur.fetchall()]

cols_for_query = [c for c in columns if c not in ("timestamp", "value")]

col_exprs = cols_for_query + [
    "timestamp",
    f"to_timezone(timestamp, '{tz}') AS timestamp_local",
    "avg(value) AS value"
]

query, tuppe = build_questdb_query(extra_cols=col_exprs, window='24h')
df = pd.read_sql(query, conn)

print(df)


# Split into one DataFrame per topic
dfs = {path: sub_df.reset_index(drop=True) 
       for path, sub_df in df.groupby("mqtt_topic")}

for topic, sub_df in dfs.items():
    # sanitize filename (replace / with _)
    fname = topic.replace("/", "_") + ".csv"
    path = os.path.join(output_dir, fname)

    # save with ISO timestamps
    sub_df.to_csv(path, index=False)
    print(f"Saved {topic} → {path}")

df_exhaust = dfs.get("sub/compressor/exhaust_temp_celsius")
df_room = dfs.get("sub/compressor/room_temp_celsius")
df_filter = dfs.get("sub/compressor/filter_temp_celsius")
df_humidifier = dfs.get("sub/compressor/output_air_puracon_humidity_adc")

df_intake_temp = dfs.get("sub/compressor/intake_temp_celsius")
df_intake_rh = dfs.get("sub/compressor/intake_rh_percent")
df_intake_dew = dfs.get("sub/compressor/intake_dew_celsius")
df_intake_pres = dfs.get("sub/compressor/intake_pres_mbar")

fig, axs = plt.subplots(4, 1, figsize=(10, 8), sharex=True)

# --- Temperature plot ---

safe_plot(axs[0], df_exhaust, "timestamp_local", "value", "Exhaust Temp", color="#d62728")
safe_plot(axs[0], df_room, "timestamp_local", "value", "Room Temp", color="#7f7f7f", linestyle="--")
safe_plot(axs[0], df_filter, "timestamp_local", "value", "Filter Temp", color="#ff7f0e")

safe_plot(axs[1], df_humidifier, "timestamp_local", "hum_mg_m3", "Humidity", color="#1f77b4", clip_lower=4, clip_upper=50)

safe_plot(axs[2], df_intake_temp, "timestamp_local", "value", "Intake Temp", color="#d62728")
safe_plot(axs[2], df_intake_dew, "timestamp_local", "value", "Intake Dew Point (°C)", color="#1f77b4")
safe_plot(axs[2], df_intake_rh, "timestamp_local", "value", "Intake RH (%)", color="#17becf")

safe_plot(axs[3], df_intake_pres, "timestamp_local", "value", "Intake Pressure (mbar)", color="#7f7f7f")

fig.suptitle("SUB-BSI Compressor 5-min average", fontsize=16, fontweight="bold")
fig.supxlabel(f"Datetime ({tz})")

axs[0].set_title("Compressor Temperatures (DS18B20)")
#axs[0].set_xlabel("Timestamp (Europe/Oslo)")
axs[0].set_ylabel("Temperature (°C)")
axs[0].legend()
#axs[0].grid(True, which="both", linestyle="--", linewidth=0.7, alpha=0.7)
add_time_grids(axs[0])  # add the 1h/6h/daily grid
axs[0].xaxis.set_major_formatter(mdates.DateFormatter("%d. %b %H:%M"))
plt.setp(axs[0].get_xticklabels(), rotation=45, ha="right")

axs[1].set_title("Output gas humidity (Puracon sensor)")
axs[1].set_ylabel("Humidity (mg/m³)")
#axs[1].set_xlabel("Timestamp")
axs[1].tick_params(axis="y")
#axs[1].grid(True, which="both", linestyle="--", linewidth=0.7, alpha=0.7)
add_time_grids(axs[1])  # add the 1h/6h/daily grid
axs[1].legend()
axs[1].xaxis.set_major_formatter(mdates.DateFormatter("%d. %b %H:%M"))
plt.setp(axs[1].get_xticklabels(), rotation=45, ha="right")

axs[2].set_title("Intake sensor (BMP280) Temp/Hum")
#axs[2].set_xlabel("Timestamp (Europe/Oslo)")
axs[2].set_ylabel("Intake temp, dewpoint, RH (%)")
axs[2].legend()
#axs[2].grid(True, which="both", linestyle="--", linewidth=0.7, alpha=0.7)
add_time_grids(axs[2])  # add the 1h/6h/daily grid
axs[2].xaxis.set_major_formatter(mdates.DateFormatter("%d. %b %H:%M"))
plt.setp(axs[2].get_xticklabels(), rotation=45, ha="right")

axs[3].set_title("Intake sensor (BMP280) Pressure")
#axs[3].set_xlabel("Timestamp (Europe/Oslo)")
axs[3].set_ylabel("Intake pressure (mbar)")
axs[3].legend()
#axs[3].grid(True, which="both", linestyle="--", linewidth=0.7, alpha=0.7)
add_time_grids(axs[3])  # add the 1h/6h/daily grid
axs[3].xaxis.set_major_formatter(mdates.DateFormatter("%d. %b %H:%M"))
plt.setp(axs[3].get_xticklabels(), rotation=45, ha="right")

plt.tight_layout()
plt.show()