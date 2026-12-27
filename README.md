# ISKCON Mahabubnagar autopost

Telegram -> Instagram and Facebook Page. It runs on GitHub and Cloudflare, so the laptop can be off.

**Set up, update or repair (same command):** `bash setup.sh`

**Daily use:** send 1 to 10 images, or one video up to 20 MB, to the bot. Then type the topic, for example `ekadashi`.
For your own caption: `post Join us this Sunday`. For a real (not AI) photo or video: `darshan real`.

| Send | What happens |
|---|---|
| `live on` / `live off` | Start / stop posting |
| `replies on` / `replies off` | Start / stop answering Instagram comments |
| `status` | See what is waiting |
| `skip` | Remove the newest waiting post |
| `cancel` | Forget unfinished images |
| `retry` / `done` | Answer when a post had a problem |

Change captions in `captions.json`, comment replies in `replies.json`, and the address, phone and timings in `config.json`. Then run `bash setup.sh` again.
