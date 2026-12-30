JARVIS iOS Application

1. Overview

The JARVIS iOS application is the native mobile interface for the personal JARVIS assistant.

The initial implementation uses SwiftUI and supports both text and voice interaction as future capabilities.

2. Technology

* Language: Swift.
* Interface: SwiftUI.
* Audio: AVFoundation.
* Speech recognition: Apple Speech framework.
* Calendar and reminders: EventKit.
* Secure credentials: Keychain.
* Local structured storage: SwiftData.
* Networking: URLSession.

3. Planned folder structure

* App/: application entry point.
* Interface/: conversation and settings screens.
* Voice/: audio and speech services.
* Intelligence/: AI provider interfaces and orchestration.
* Calendar/: calendar and reminders integration.
* Memory/: local conversation data.
* Security/: authentication and permission management.

4. Development principles

* Native iOS implementation.
* Modular architecture.
* Clear separation between interface and intelligence.
* Explicit user permissions.
* Secure credential storage.
* Local and remote AI provider support.

5. Build requirements

A compatible Mac and Xcode installation are required to compile, sign, and test the iOS application.

This directory represents the initial project foundation, not a finished application.
