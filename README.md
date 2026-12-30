# JARVIS Mobile

Initial mobile foundation for the personal JARVIS project.

## Product decisions
- First platform: iOS.
- Processing: hybrid (local and remote providers behind one interface).
- Interaction: voice and text.
- Desktop integration: authenticated connection to the user's own desktop JARVIS instance.

## Principles
1. Keep conversation orchestration independent of any AI provider.
2. Keep iOS capabilities behind native platform adapters.
3. Ask for permissions only when the user enables a feature that needs them.
4. Store secrets in iOS Keychain; never commit API keys.
5. Do not assume the original Windows-specific tools work on iOS.
6. Preserve the upstream MIT license and copyright notices in derivative work.

## Planned layout
- `mobile/JarvisIOS/`: native iOS application.
- `mobile/shared/api-contracts/`: platform-neutral API contracts.
- `mobile/documentation/`: architecture and implementation notes.

Building and testing the iOS app requires macOS and a compatible Xcode installation.
