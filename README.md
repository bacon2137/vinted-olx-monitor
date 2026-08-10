# Vinted & OLX Monitor

Monitors Vinted.pl and OLX.pl searches and sends instant push notifications via [ntfy](https://ntfy.sh).

## Setup

1. Install the **ntfy** app on your iPhone from the App Store
2. Subscribe to your topic (default: `my-vinted-olx-alerts`) — change this in `config.json` to something unique/private
3. Edit `config.json` to add your searches
4. Push this repo to GitHub — the workflow runs every 5 minutes

## Config

Edit `config.json`:

```json
{
  "ntfy_topic": "my-vinted-olx-alerts",
  "searches": [
    {
      "name": "Nike Air Max",
      "platform": "vinted",
      "query": "nike air max",
      "min_price": null,
      "max_price": 200
    }
  ]
}
```

## Important Notes

- Change `ntfy_topic` to a unique string (anyone who knows the topic can see your notifications)
- GitHub Actions free tier: 2000 minutes/month — every 5 min check uses ~6 sec, so ~26 hours/month
- Vinted may require additional auth headers if they block requests; consider using cookies from env secrets
