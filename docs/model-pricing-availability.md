# Multi-Agent Debate Room
## Model Selection, API Access, and Pricing Comparison

1. **Key Takeaways**

- **Base prices are low.** On the cheapest tiers (GPT-6 Luna and Claude Haiku 5.5) a three-round debate costs well under one cent. That being said, costs could be expensive if there are a lot of reasoning tokens used or during debates with a lot of rounds.
- **GPT-6 Luna and Claude Haiku 5.5 are priced identically** (\$0.10 input / \$0.50 output).
- **Free tiers are good for building, not for the main study.** Groq's free tier allows roughly 8,000 tokens per minute and 200,000 per day on gpt-oss-120b, which is only a handful of debates per day. Gemini's free tier may use prompts to improve Google products.
- **Output caps must leave room for reasoning.** On all three major providers, reasoning tokens count against the output limit and bill.

**2\. Potential Models and Pricing**

| Provider    | Model (API ID)                                                | Input        | Output       | Cached input | Notes                                                                                    |
| ----------- | ------------------------------------------------------------- | ------------ | ------------ | ------------ | ---------------------------------------------------------------------------------------- |
| OpenAI      | GPT-6 Luna (gpt-6-luna)                                       | \$0.10       | \$0.50       | \$0.01       | Cheapest OpenAI tier; 1.05M-token context                                                |
| OpenAI      | GPT-6 Sol (gpt-6-sol)                                         | \$2          | \$10         | \$0.20       | GPT-6.1 Sol replaced it on Sept 29 at the same price                                     |
| OpenAI      | GPT-6 Astra (gpt-6-astra)                                     | \$10         | \$50         | \$1          | Flagship; reasoning cannot be turned off                                                 |
| Anthropic   | Claude Haiku 5.5 (claude-haiku-5-5)                           | \$0.10       | \$0.50       | \$0.01       | Rates apply to prompts up to 100K tokens; \$0.50 / \$2.50 above that                     |
| Anthropic   | Claude Sonnet 5.5 (claude-sonnet-5-5)                         | \$2          | \$10         | \$0.10       | 1M-token context                                                                         |
| Anthropic   | Claude Opus 5.5 (claude-opus-5-5)                             | \$4          | \$20         | \$0.20       | 1M-token context                                                                         |
| Anthropic   | Claude Fable 5.1 (claude-fable-5-1)                           | \$10         | \$50         | \$0.25       | Flagship                                                                                 |
| Google      | Gemini 3.5 Flash-Lite (gemini-3.5-flash-lite)                 | \$0.30       | \$2.50       | \$0.03       | Cheapest current Gemini; minimal thinking by default                                     |
| Google      | Gemini 3.6 Flash (gemini-3.6-flash)                           | \$1.50       | \$7.50       | \$0.15       | Released July 21, 2026; thinking billed as output                                        |
| Google      | Gemini 3.1 Pro (gemini-3.1-pro-preview)                       | \$2          | \$12         | not found    | \$4 / \$18 for prompts above 200K tokens                                                 |
| Open weight | Llama 3.3 70B on Vertex AI (meta/llama-3.3-70b-instruct-maas) | about \$0.72 | about \$0.72 | n/a          | One aggregator's figure; other hosts list roughly \$0.13–\$0.21 in and \$0.40–\$0.63 out |
| Open weight | gpt-oss-20b / gpt-oss-120b                                    | free locally | free locally | n/a          | Run with Ollama; also on Groq's free tier                                                |

**3\. What a Debate Actually Costs**

- A three-round debate is six debater turns plus one judge round.
- The full transcript is re-sent on every turn.
- So, the whole debate totals about **20,000 input tokens** and **4,000 output tokens**.
  - The "5x output" columns are a worst-case scenario (for reasoning tokens).
    - One tracker measured Gemini 3.6 Flash thinking tokens at roughly six times its answer tokens at default settings.
- Note: Long-prompt surcharges: OpenAI doubles input and raises output 1.5x above 272K tokens; Haiku 5.5 moves to a higher rate above 100K; Gemini Pro rates rise above 200K.

| Model tier                                    | Per debate | 64 debates | Per debate, 5x output | 64 debates, 5x output |
| --------------------------------------------- | ---------- | ---------- | --------------------- | --------------------- |
| GPT-6 Luna / Claude Haiku 5.5                 | \$0.004    | \$0.26     | \$0.012               | \$0.77                |
| Gemini 3.5 Flash-Lite                         | \$0.016    | \$1.02     | \$0.056               | \$3.58                |
| Llama 3.3 70B on Vertex (no hidden reasoning) | \$0.017    | \$1.11     | \$0.017               | \$1.11                |
| Gemini 3.6 Flash                              | \$0.06     | \$3.84     | \$0.18                | \$11.52               |
| GPT-6 Sol / Claude Sonnet 5.5                 | \$0.08     | \$5.12     | \$0.24                | \$15.36               |
| Claude Opus 5.5                               | \$0.16     | \$10.24    | \$0.48                | \$30.72               |
| GPT-6 Astra / Claude Fable 5.1                | \$0.40     | \$25.60    | \$1.20                | \$76.80               |

**4\. API Access/Billing**

**OpenAI (direct API)**

- New API accounts use prepaid billing: you must buy credits first (minimum \$5, default \$10).
- When the balance runs out, requests return a billing error.
- Tool use on Astra requires the Responses API. Reasoning tokens are billed as output.

**Anthropic (direct API)**

- Billed per token through the Claude API.
- Claude models are also offered through Google Cloud.

**Google (Gemini API and Vertex AI)**

- A free Gemini API key is available from Google AI Studio. The free tier is rate-limited per project (extra keys do not help).
- The same models are available through Vertex AI under our GCP project, billed to GCP.
- Thinking tokens are billed at the output rate.

**Vertex AI Model Garden (GCP)**

- Managed (serverless) APIs for Llama and partner models (so there's no infrastructure to run).
- Billed to the GCP project.

**OpenRouter**

- One key for many models; paid models bill per token from a prepaid balance (minimum purchase \$5).
- Models with the :free suffix cost nothing per token but are capped at 20 requests per minute, and 50 requests per day until the account has bought \$10 of credits in total, after which the cap is 1,000 per day. Free capacity can change or disappear, and some free models require enabling logging or training in privacy settings. A negative balance returns errors even for free models.
- Which settings work depends on the underlying model and provider.

**5\. Supported Settings**

**Reasoning effort and thinking**

- **OpenAI:** reasoning.effort from none to max on Sol and Luna (default medium); Astra supports low to max and cannot be switched off; GPT-6.1 Sol dropped the none option.
- **Claude:** effort levels low, medium, high, xhigh, max via the effort parameter, with adaptive thinking. Defaults reported: medium for Haiku 5.5 and Opus 5.5, high for Sonnet 5.5. The old manual thinking budget returns an error.
- **Gemini 3.x:** thinking_level of minimal, low, medium or high (3.6 Flash defaults to medium). The older thinking_budget is deprecated.
- **gpt-oss:** configurable reasoning level; Llama has none.
- Higher effort raises latency and cost. A cheap model at high effort can cost more than expected.

**Output length and "argument length"**

- Output limits (max_output_tokens, max_tokens) include reasoning tokens on OpenAI, Anthropic and Gemini. A small cap can be used up by thinking, leaving a truncated or empty answer. This ties directly to the token-truncation problem Nicholas raised.
- To control argument length, combine a prompt instruction (for example, a word limit) with an output cap that leaves headroom for reasoning, and record both.

**6\. Low-Cost Project Plan**

**Development.** Use GPT-6 Luna or Claude Haiku 5.5 at low effort, one-round debates, and strict output caps. At the Section 4 estimates, \$5 of OpenAI credits covers roughly 400 to 1,200 debates.

**Main study.** Choose the final model panel, agree a spending cap, run a 3 - 5 debate pilot to measure real token use, then launch the full batch.

**Other ways to control costs:**

- Prepaid credits only, with auto-recharge off, so the balance is a hard cap.
- Log tokens and estimated cost on every run, and alert when a run exceeds a threshold.
- Keep reasoning effort low during development.
- Keys in environment files that are git-ignored; each person uses their own key where possible; rotate any key that is exposed.

**7\. Summary/Recommendations**

- **For development, use** GPT-6 Luna (or Haiku 5.5) as debaters and judge.
- **For the main study:**
  - **We could do a same-tier matchup:** GPT-6 Luna vs. Claude Haiku 5.5 with judge from a third family or a stronger tier (for example Gemini 3.6 Flash or GPT-6 Sol) to reduce the chance the judge favors its own provider's style.
    - Estimated total for 64 debates: a few dollars.
  - **We could do a same company matchup:** for "does a stronger model always win?": same provider, different tiers (e.g. Luna vs. Sol, or Haiku vs. Sonnet).
    - Estimated total for 64 debates: \$3–\$8.
