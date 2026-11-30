# Home Network Monitor
## Screenshots

## Screenshots

![Dashboard](screenshots/Network_Monitor_Dashboard.png)
![Outages and devices](screenshots/Outages.png)

Watches my apartment's internet around the clock. It logs every outage, tracks connection speed, spots new devices on the Wi-Fi, and sends alerts to my phone.

Built from real IT support experience: at a veterinary emergency hospital I handled network drops, printer failures, and workstation issues. This tool does the watching for me.

## What it does

- **Internet check every minute:** up or down, plus response time in milliseconds
- **Finds the cause:** if the internet is down but the router answers, the problem is the provider; if the router doesn't answer, restart the router
- **DNS check:** catches the "connected but nothing loads" problem
- **Outage log:** start time, end time, and length of every outage, which is proof when calling the internet provider
- **Device scan:** lists everything on the Wi-Fi and alerts on devices it hasn't seen before
- **Phone alerts** through [ntfy](https://ntfy.sh) (free, no account): internet down, back up, new device
- **Dashboard:** uptime %, outages, response time chart, and a device list you can name

## How to run it

Requires Python 3.

1. Install what's needed:
   ```
   py -m pip install -r requirements.txt
   ```
2. Open `config.py` and set `ROUTER_IP`. On Windows, run `ipconfig` and use the "Default Gateway" address.
3. Start the monitor and leave it running:
   ```
   py monitor.py
   ```
4. In a second terminal, open the dashboard:
   ```
   py -m streamlit run dashboard.py
   ```

**Phone alerts (optional):** install the ntfy app, subscribe to a hard-to-guess topic name, and put that name in `config.py` as `NTFY_TOPIC`.

## How it's built

| File | What it does |
| --- | --- |
| `checks.py` | Internet, router, and DNS checks; device scan (Windows, Mac, Linux) |
| `analysis.py` | Uptime %, outage detection, alert decisions |
| `storage.py` | Saves results to a SQLite database |
| `alerts.py` | Push notifications through ntfy |
| `monitor.py` | Runs the checks on a schedule |
| `dashboard.py` | Streamlit dashboard |
| `test_network.py` | Automated tests using sample command output |

Tech: Python, SQLite, Streamlit, pandas, pytest. Checks run in parallel threads for the device scan.

Run the tests:

```
py -m pip install pytest
py -m pytest
```

## Roadmap

- [x] Internet, router, and DNS monitoring with outage log
- [x] Device scan with new-device alerts
- [x] Dashboard and phone alerts
- [ ] Daily speed test (download and upload)
- [ ] Run 24/7 on a Raspberry Pi
- [ ] Temperature and humidity sensor
- [ ] Water leak sensor under the sink
