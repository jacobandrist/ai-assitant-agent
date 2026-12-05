# Pi Life Assistant Privacy Policy

Effective date: December 4, 2026

Pi Life Assistant is a self-hosted personal application maintained by Jacob Andrist for private, single-user use. This policy describes the current application, including its optional WHOOP integration.

## Information stored

The application stores the information its owner chooses to enter: meals and photographs, workouts, study sessions, water intake, activities, goals, messages, tasks, ideas, wishlist items, and saved knowledge resources. Records and attachments are kept on the owner's hosting device, such as a Raspberry Pi or MacBook.

With permission through WHOOP's authorization screen, the application reads WHOOP recovery, sleep, physiological cycle, and workout data. This can include recovery and strain scores, heart rate, heart-rate variability, sleep measurements, and activity timestamps. Access and refresh tokens are stored server-side so the application can retrieve authorized data. The application does not collect the owner's WHOOP password.

## How information is used

Personal records support the dashboard, tracking, search, and optional learning and assistant features. WHOOP information is used to display personal health and workout readings. WHOOP synchronization is initiated by the owner and currently requests a rolling 30-day window. WHOOP workout minutes contribute to dashboard movement totals and charts. Matching manual workout sessions are counted once when their time intervals overlap substantially. WHOOP records remain in the separate integration store, and cycle energy burned is displayed separately from food calories consumed.

The application does not sell personal information, use it for advertising, or include advertising or third-party analytics trackers.

## External services

- **WHOOP:** Connecting and synchronizing communicates with WHOOP's authentication and API services. WHOOP processes those requests under its own policies. The application requests read access and offline access for token refresh.
- **OpenAI:** Optional AI features send selected information to OpenAI, such as a meal photo, a message, relevant manually logged records, or saved source text needed for the requested analysis, answer, or learning session. Less common plain-language logging requests may also be sent for interpretation. The current WHOOP integration does not send its synchronized records or WHOOP credentials to OpenAI. The owner could independently include such information in a message or uploaded content. Provider processing is governed by OpenAI's applicable policies.
- **Public websites:** Saving a public article through Inbox can request its original URL to extract readable text. The destination website receives the requested URL and the hosting device's outbound IP address. The extractor does not send browser cookies or account credentials. Imported source text remains local unless an AI feature uses it.
- **Tailscale:** When configured, Tailscale provides private remote connectivity and HTTPS. Its network services operate under Tailscale's policies. This application does not require public internet exposure or Tailscale Funnel.

## Storage and protection

API keys and integration credentials remain server-side and are not included in normal browser API responses. WHOOP credentials and cached readings are held in a separate local SQLite file with owner-only file permissions. These permissions are not database encryption. The owner is responsible for the hosting device, account security, access controls, and any backups. Private HTTPS access is recommended for remote use.

## Retention, disconnecting, and deletion

Personal records remain on the hosting device until removed by the owner. Some interface deletion actions archive records instead of permanently erasing them; original Inbox messages and associated records may remain. Complete removal can require deleting the relevant local storage and backups.

The confirmed WHOOP Disconnect action attempts to revoke access with WHOOP and clears the active local WHOOP credentials and cached readings after successful revocation. If revocation fails, the application reports an error and the owner can retry or manage the authorization through WHOOP. Disconnection does not remove manually entered records, erase independent backups, or guarantee forensic erasure from storage media. The owner controls backup retention and deletion.

## Scope and changes

This is a personal testing application, not a public health service or a medical advice provider. Other self-hosted installations are controlled by their respective operators. This policy will be updated when this application's data practices materially change.

## Contact

For privacy questions, contact the maintainer through the [project's GitHub issues page](https://github.com/jacobandrist/ai-assitant-agent/issues). Issues are public: do not include health records, passwords, API keys, or access tokens. For a private installation, contact its owner directly to request access to or deletion of its stored information.
