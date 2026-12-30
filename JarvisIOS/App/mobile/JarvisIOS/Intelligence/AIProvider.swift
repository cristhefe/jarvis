
import Foundation

struct ChatMessage: Identifiable, Codable {
    let id: UUID
    let role: MessageRole
    let content: String
    let createdAt: Date

    init(
        id: UUID = UUID(),
        role: MessageRole,
        content: String,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.role = role
        self.content = content
        self.createdAt = createdAt
    }
}

enum MessageRole: String, Codable {
    case user
    case assistant
    case system
}

enum AIProviderType {
    case local
    case remote
}

protocol AIProvider {
    var name: String { get }
    var type: AIProviderType { get }

    func send(
        messages: [ChatMessage]
    ) async throws -> ChatMessage
}
