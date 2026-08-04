# Privacy Policy

**Last updated:** August 4, 2026

This Privacy Policy explains what data Brick Tamland (the "Bot") handles when you use it. The Bot is a Discord bot that returns weather forecasts for US ZIP codes.

By using the Bot, you agree to the practices described here.

## 1. Data We Collect

The Bot does not maintain a user database and does not create accounts.

When you run the `/weather` command, Discord transmits the following to the Bot as part of the interaction:

- The ZIP code you supplied as a command argument
- Your Discord user ID and username
- The server (guild) ID and channel ID where the command was used

This information is held in memory only for as long as it takes to process the command and send a reply. It is not written to a database and is not retained after the response is delivered.

## 2. What We Do Not Collect

The Bot does not:

- Read, store, or process message content in your server
- Track your activity, presence, or membership
- Collect your real-world location, IP address, or device information
- Build profiles of users or servers
- Use cookies or any tracking technology

The Bot runs with Discord's default gateway intents and does not request the Message Content privileged intent.

## 3. Data Shared With Third Parties

To fulfill a `/weather` request, the ZIP code you provide is transmitted to:

- **Zippopotam.us** — to convert the ZIP code to coordinates
- **National Weather Service (weather.gov)** — to retrieve the forecast for those coordinates

Only the ZIP code and resulting coordinates are sent. Your Discord identity is **not** shared with either service. These are independent services with their own privacy practices, over which the operator has no control.

The Bot does not sell, rent, or share your data with any other party.

## 4. Logs

The Bot's hosting process writes operational logs, which may include timestamps, error messages, and stack traces. These are used solely for debugging and keeping the Bot running.

Logs are stored on the operator's server, are not shared with anyone, and are rotated or deleted periodically. They are not analyzed for any purpose beyond diagnosing faults.

## 5. Data Retention

Because the Bot stores no user data, there is nothing to retain. Command inputs exist only in memory during processing.

Operational logs (Section 4) are the only persistent artifact, and they are not maintained as a record of user behavior.

## 6. Your Rights

Since no personal data is stored, there is generally nothing to access, correct, or delete. If you believe the Bot holds data about you, or you want operational logs referencing you removed, contact the operator using Section 8 and the request will be honored where technically feasible.

To stop all data processing entirely, remove the Bot from your server or stop using its commands.

## 7. Children's Privacy

The Bot is not directed at children. Discord requires users to meet a minimum age to hold an account; you must satisfy Discord's age requirements to use the Bot.

## 8. Changes and Contact

This Policy may be updated at any time, with the "Last updated" date reflecting the most recent revision. Continued use after changes constitutes acceptance.

Questions or requests may be directed to the repository at
https://github.com/DingVersion3/weather-discord