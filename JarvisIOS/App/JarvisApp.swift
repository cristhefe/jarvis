
import SwiftUI

@main
struct JarvisApp: App {
    var body: some Scene {
        WindowGroup {
            ConversationView()
        }
    }
}

struct ConversationView: View {
    @State private var message = ""

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                Spacer()

                Image(systemName: "sparkles")
                    .font(.system(size: 56))
                    .foregroundStyle(.blue)

                Text("J.A.R.V.I.S.")
                    .font(.largeTitle)
                    .fontWeight(.bold)

                Text("Seu assistente pessoal")
                    .foregroundStyle(.secondary)

                Spacer()

                HStack(spacing: 12) {
                    TextField("Digite sua mensagem...", text: $message)
                        .textFieldStyle(.roundedBorder)

                    Button {
                        // Message handling will be implemented next.
                        message = ""
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.system(size: 30))
                    }
                    .disabled(message.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                .padding()
            }
            .navigationTitle("JARVIS")
        }
    }
}
