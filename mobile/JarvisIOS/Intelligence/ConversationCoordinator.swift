
import Foundation
import SwiftUI

@MainActor
final class ConversationCoordinator: ObservableObject {
    @Published private(set) var messages: [ChatMessage] = []
    @Published private(set) var isProcessing = false
    @Published var errorMessage: String?

    private let provider: any AIProvider

    init(provider: any AIProvider) {
        self.provider = provider
    }

    func send(_ text: String) async {
        let content = text.trimmingCharacters(
            in: .whitespacesAndNewlines
        )

        guard !content.isEmpty, !isProcessing else {
            return
        }

        let userMessage = ChatMessage(
            role: .user,
            content: content
        )

        messages.append(userMessage)
        isProcessing = true
        errorMessage = nil

        defer {
            isProcessing = false
        }

        do {
            let response = try await provider.send(
                messages: messages
            )
            messages.append(response)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
