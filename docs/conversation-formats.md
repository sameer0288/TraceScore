# Conversation import formats

`POST /conversations/upload` accepts `.json`, `.csv` and `.txt` (max 5 MB). Every format keeps
the speaker of each message, timestamps, the channel (`phone`, `email`, `chat`) and the assigned agent.

Agents are matched to existing **Support Agent** users of the organization by email first, then by name.
Unmatched agents are kept as a plain `agent_name`.

Uploading the same transcript twice is safe: conversations are de-duplicated per organization by a
hash of channel + speakers + text. Bad items are reported in `errors` and do not block the rest of the file.

## JSON

```json
{
  "conversations": [
    {
      "id": "CHAT-2041",
      "channel": "chat",
      "subject": "Refund for annual plan",
      "customer_name": "Mia Lopez",
      "agent": { "name": "Priya Nair", "email": "priya@northwind.test" },
      "messages": [
        { "speaker": "customer", "name": "Mia Lopez", "text": "Can I get a refund?", "timestamp": "2026-11-03T09:12:00Z" },
        { "speaker": "agent", "text": "Yes, within 30 days of purchase.", "timestamp": "2026-11-03T09:12:40Z" }
      ]
    }
  ]
}
```

A bare list of conversations is also accepted.

## CSV

One row per message, grouped by `conversation_id` in file order.

Required columns: `conversation_id, channel, speaker_role, text`.
Optional: `speaker_name, timestamp, subject, customer_name, agent_name, agent_email`.

## TXT

Conversations are separated by a line containing `===`. Header lines start with `#`.

```text
# id: CALL-1001
# channel: phone
# agent: Priya Nair <priya@northwind.test>
# customer: Dan Brooks
# subject: Double charge on invoice
[2026-11-02 10:01:12] Agent (Priya Nair): Thanks for calling, how can I help?
[2026-11-02 10:01:30] Customer: I was charged twice this month.
```

Lines without a `Speaker:` prefix continue the previous message, so multi-line email bodies work.
Accepted speaker words: agent/support/rep, customer/client/caller, system/bot/ivr.
