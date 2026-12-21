# powertech-poster

Posts to the Powertech Auto Services Instagram on a schedule, using the official Instagram API.
It runs on GitHub's free scheduler every hour, so no laptop has to stay on.

## How it works

1. Photos go in `posts/images/` (JPEG only).
2. Each post is one entry in `posts/queue.json`:

```json
{
  "image": "g-class-before-after.jpg",
  "caption": "Caption text here",
  "date": "2026-12-28",
  "time": "18:00",
  "approved": false
}
```

- For a post with several photos (up to 10), use `"images": ["a.jpg", "b.jpg"]` instead of `"image"`.
- `date` and `time` are Dubai time.
- A post only goes out once `approved` is `true`. Mohamad approves every post before it goes live.
- After posting, the script adds `posted_id` to that entry so it never posts twice.

3. `config.json` has `"live": false` until the first test passes. While it's off, the script only says what it would post.

## The access key

The Instagram access key lives in this repository's secrets as `IG_ACCESS_TOKEN`
(Settings > Secrets and variables > Actions). It is never written in a file or printed in the logs.

## Testing

Actions tab > "Post to Instagram" > "Run workflow" > choose `check`. That only confirms the access key works.
