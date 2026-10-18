from llama import ChatMessage, ChatRequest, LlamaClient, Settings


def main() -> None:
    client = LlamaClient(Settings())
    try:
        response = client.complete(
            ChatRequest(
                messages=[
                    ChatMessage(
                        role="user", content="Suggest a 3-day itinerary for Paris."
                    )
                ],
            )
        )
        print(response.choices[0].message.content)
    finally:
        client.close()


if __name__ == "__main__":
    main()
