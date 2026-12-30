JARVIS Desktop API — Version 1

1. Purpose

Define the initial communication contract between the JARVIS iOS application and the user’s desktop JARVIS instance.

This document describes a proposed API. It does not represent an implemented server.

2. Transport

* Protocol: HTTPS.
* API prefix: /api/v1.
* Data format: JSON.
* Character encoding: UTF-8.
* All communication must use encrypted transport.

3. Device pairing

Pairing must be initiated by the user.

The desktop application generates a temporary pairing code. The mobile application submits the code to the desktop instance.

Pairing codes must:

* Expire after a short period.
* Be single-use.
* Be validated by the desktop.
* Never be stored in source code.

4. Authentication

After successful pairing:

* The desktop establishes an authenticated device session.
* Credentials are stored securely on iOS using Keychain.
* Requests without valid authentication are rejected.
* The user can revoke a paired device.

5. Endpoints

GET /api/v1/health

Checks whether the desktop instance is reachable.

Example response:

{
  "status": "online",
  "api_version": "1"
}

POST /api/v1/pairing/approve

Approves a pairing request using a temporary pairing code.

Example request:

{
  "pairing_code": "USER_ENTERED_CODE",
  "device_name": "JARVIS iPhone"
}

GET /api/v1/capabilities

Returns the capabilities explicitly exposed by the desktop instance.

Example response:

{
  "capabilities": [
    "conversation",
    "reminders",
    "notes"
  ]
}

6. Error handling

Responses must use appropriate HTTP status codes.

The API must not expose internal secrets, file paths, credentials, or sensitive debugging information.

7. Security requirements

* HTTPS is mandatory.
* Pairing requires user authorization.
* Authentication is required for protected endpoints.
* Rate limiting must be implemented.
* Sensitive actions require explicit confirmation.
* No unrestricted remote shell or arbitrary command execution is permitted.

8. Future extensions

Possible future features include:

* Conversation synchronization.
* Desktop notifications.
* Secure file exchange.
* Calendar synchronization.
* Remote task execution through an explicit permission system.

All extensions must preserve the security principles defined in this contract.
