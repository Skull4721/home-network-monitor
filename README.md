# Home Network Monitor

When a site stops loading, it helps to know whether the router answered, a public address was reachable, and DNS could resolve a name. This Python monitor records those results separately in SQLite. A password-protected dashboard on the same computer shows the last hour, day, or week.

![Daily connection history with two interruptions and a latency chart](screenshots/Network_Monitor_Dashboard.png)

## Reading the history

The monitor checks once a minute by default. It reads the private IPv4 gateway from the local routing table unless a local setting overrides it. Without a private gateway, internet and DNS checks continue and the router status stays unverified. It times a TCP connection to a public DNS server and tries a second server if the first fails. That measurement is connection latency in milliseconds. A network that blocks outbound DNS traffic can fail both checks even when other services work.

Uptime is the percentage of successful samples. Missing samples leave gaps in the chart. An interruption that spans a gap has an unknown recovery time, and old data is marked as stale.

![Outage history showing the start, recovery time, and duration of two interruptions](screenshots/Outages.png)

## Devices and notifications

The device list comes from the computer’s IPv4 neighbor table. It can miss devices that haven’t communicated with the computer, and a device with a rotating MAC address may appear more than once. The first populated list establishes a baseline.

Optional ntfy alerts report connection changes, DNS failures and recoveries, and counts of newly observed devices. Names, IP addresses and MAC addresses stay in the local database. Failed deliveries are queued for up to a day, with room for 256 events.

Both screenshots use simulated connection history.
