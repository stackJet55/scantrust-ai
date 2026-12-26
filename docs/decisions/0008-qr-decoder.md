# 0008 Reading QR codes with zxing-cpp

Status: implemented for Phase 3, team approval pending. It replaces OpenCV, which Phase 1 chose.

## Why the first decoder had to go

- **One image could stop the service.** A picture full of drawn squares that look like the corners of
  a QR code kept OpenCV busy for more than 25 seconds. Its other detector took 9.5 seconds and
  923 MB, and larger pictures used many gigabytes. Previews need no permission and no account, so
  anyone could have done this.
- **It overlooked codes.** With two codes in one picture it missed one in 7 to 18 of 40 test
  pictures. A user who sees only one of two codes cannot know that there is another.
- **It could not read light codes on a dark background.**

## What was compared

Synthetic pictures only, on one machine, 27 December 2026.

| Test | OpenCV | zxing-cpp 3.2.2 |
|---|---|---|
| Both of two codes read: clean, rotated, tilted, photo-like | 28, 33, 22 and 23 of 40 | 200, 200, 200 and 199 of 200 |
| Light code on a dark background | 0 of 25 | 200 of 200 |
| One code: clean, rotated, tilted, shadow, noise, small, photo-like | Not run | 200 of 200 each |
| One blurred code | Not run | 199 of 200 |
| Wrong text, or a code that is not there | Not counted | None |
| Picture with 400 drawn corners | More than 25 s | 0.02 s, 86 MB |
| Installed size, with what it needs | 227 MB | 2 MB |

## How it is used

- Only the common QR code (model 2) is searched. A code that is found but cannot be read is shown to
  the user as unreadable.
- **A picture is reduced to 4 million pixels before the search.** The time grows with the square of
  the number of drawn corners. At this size the worst picture we could make takes 3 seconds and
  58 MB. The same small codes were found as at 12 million pixels.
- The limits stay as they were: 10 MiB, 40 million pixels, 12,000 pixels a side. They are checked
  before the picture is unpacked.
- The largest accepted picture needs up to 732 MB in the packaged API, for a WebP with transparency.
  Unpacking it takes most of that. The API function has 1,769 MB.

OpenCV stays as a development tool. The tests use it to draw codes, so that the decoder is never
tested with codes it made itself.

## Known limits

- A tiny code in a very large picture can be missed. At 40 million pixels that means narrower than
  about 1/45 of the side for a short address, and 1/16 for one of 156 characters. The user then sees
  that no readable code was found, and can crop the picture.
- Micro QR and rMQR codes are not read, as before.
