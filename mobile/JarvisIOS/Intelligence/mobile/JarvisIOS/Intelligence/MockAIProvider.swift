
import Foundation

struct MockAIProvider: AIProvider {
    let name = "JARVIS Test Provider"
    let type: AIProviderType = .local

    func send(
        messages: [ChatMessage]
    ) async throws -> ChatMessage {

        let lastMessage = messages.last {
            $0.role == .user
        }

        let response = """
        Olá! Sou o JARVIS.

        Recebi sua mensagem:
        \(lastMessage?.content ?? "")

        Meu núcleo de conversação está funcionando em modo de teste.
        """

        return ChatMessage(
            role: .assistant,
            content: response
        )
    }
}
