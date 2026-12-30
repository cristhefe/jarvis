JARVIS Mobile — Architecture

1. Product direction

JARVIS Mobile is the mobile extension of the personal JARVIS assistant.

Initial decisions:

* Platform: iOS.
* Processing: hybrid (local and remote AI providers).
* Interaction: voice and text.
* Desktop integration: authenticated communication with the user’s own desktop JARVIS instance.

2. High-level architecture

The application should be divided into independent layers:

Presentation

* Native SwiftUI interface.
* Conversation screen.
* Voice interaction controls.
* Settings and permissions screens.

Conversation Core

* Conversation coordinator.
* Message history management.
* Context handling.
* AI provider selection.

AI Providers

* Local provider adapter.
* Remote provider adapter.
* Common provider protocol.
* Provider availability and error handling.

Tools and Permissions

* Central tool registry.
* Explicit permission checks.
* User confirmation for sensitive actions.
* No unrestricted command execution.

Native iOS Integrations

* Apple Speech for speech recognition.
* AVFoundation for audio handling.
* EventKit for Calendar and Reminders.
* Keychain for secrets.
* SwiftData for local structured data.
* URLSession for network communication.

3. Architectural principles

1. The conversation core must not depend directly on a specific AI vendor.
2. AI providers must implement a shared interface.
3. Native iOS capabilities must be accessed through dedicated adapters.
4. Permissions must be requested only when a feature requires them.
5. API keys and credentials must never be stored in source code.
6. Sensitive actions must require explicit authorization.
7. Windows-specific functionality must not be assumed to work on iOS.
8. Preserve the original project’s MIT license and copyright notices.

4. Desktop communication

The mobile application will communicate with the desktop assistant through an authenticated HTTPS API.

The communication layer must support:

* Device pairing.
* Authentication.
* Health checks.
* Capability discovery.
* Structured messages.
* Secure error handling.

The API contract is documented separately in:

mobile/shared/api-contracts/desktop-api-v1.md

This contract is a proposal and does not imply that the desktop server has already been implemented.

5. Voice interaction

Voice functionality will use native iOS frameworks.

Initial capabilities:

* Speech recognition.
* Text-to-speech.
* Microphone permission management.
* Voice and text conversation modes.

Continuous background activation through a custom wake word must respect iOS background execution and privacy restrictions.

6. Security

* Store credentials in Keychain.
* Use encrypted network connections.
* Authenticate paired desktop devices.
* Apply least-privilege permissions.
* Require confirmation for sensitive operations.
* Never expose unrestricted remote shell access.

7. Development roadmap

Phase 1 — Foundation

* Create SwiftUI application structure.
* Define AI provider protocol.
* Establish shared API contracts.
* Document architecture.

Phase 2 — Conversation

* Implement conversation coordinator.
* Add message history.
* Connect a mock AI provider.
* Build the initial text interface.

Phase 3 — Desktop integration

* Implement device pairing.
* Establish authenticated communication.
* Add capability discovery.

Phase 4 — Voice

* Integrate speech recognition.
* Integrate audio output.
* Add voice interaction controls.

Phase 5 — Intelligence and native tools

* Add local AI provider support.
* Add remote AI provider support.
* Integrate Calendar and Reminders.
* Implement permission management.

8. Build requirements

Building and testing the native iOS application requires macOS and a compatible version of Xcode.

The current source files are an initial foundation and must be tested and refined before production use.
