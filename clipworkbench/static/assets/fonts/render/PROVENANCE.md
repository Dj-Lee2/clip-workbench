# Render font provenance

Unmodified open-licensed fonts bundled so that caption/title rendering (Pillow) and the browser
preview can offer the same bold display faces on every platform. Selected only by the explicit
preset `font` field; the default `gothic` keeps using the operating system's Korean gothic font.

| Key | Family | Source (official, HTTPS) | License |
| --- | --- | --- | --- |
| `bold` | Pretendard Bold | https://raw.githubusercontent.com/orioncactus/pretendard/v1.3.9/packages/pretendard/dist/public/static/Pretendard-Bold.otf | SIL OFL 1.1 (`Pretendard-OFL.txt`) |
| `black-han-sans` | Black Han Sans Regular | https://raw.githubusercontent.com/google/fonts/main/ofl/blackhansans/BlackHanSans-Regular.ttf | SIL OFL 1.1 (`BlackHanSans-OFL.txt`) |
| `do-hyeon` | Do Hyeon Regular | https://raw.githubusercontent.com/google/fonts/main/ofl/dohyeon/DoHyeon-Regular.ttf | SIL OFL 1.1 (`DoHyeon-OFL.txt`) |
| `jua` | Jua Regular | https://raw.githubusercontent.com/google/fonts/main/ofl/jua/Jua-Regular.ttf | SIL OFL 1.1 (`Jua-OFL.txt`) |

- Retrieved 2026-11-16 over HTTPS with curl; no conversion or subsetting. License files are the exact
  upstream `OFL.txt` / `LICENSE` texts including copyright and Reserved Font Name notices.
- Black Han Sans, Do Hyeon and Jua cover the KS X 1001 Hangul set, not every modern syllable or symbol.
  The renderer checks actual glyph coverage and falls back to Pretendard Bold (then the system gothic)
  for the whole video with a visible warning; it never draws missing-glyph boxes silently.
- CapCut drafts keep editable text with CapCut's own fonts; these binaries are not copied into drafts.

## Integrity (SHA-256)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| BlackHanSans-OFL.txt | 4399 | `c324192c8b3a988bae45a9a7e4ac1258b684739003bda114e0523423440457c9` |
| BlackHanSans-Regular.ttf | 998424 | `31960809284026681774a8e52dc19ebcad26cf69b0ad9d560f288296fbb52739` |
| DoHyeon-OFL.txt | 4347 | `de5ff32211a4340b01477af39ee339d639438955e409f79b666d4b9207f3c92c` |
| DoHyeon-Regular.ttf | 879764 | `35644be7f28e0a68a447b1f7af351dcde5674b870f24f7b5f43e26d00b4ab653` |
| Jua-OFL.txt | 4342 | `44a7c6e4c5572392ae122d3b1d8c6ba6fd640a7797e675384585d947f2773e3c` |
| Jua-Regular.ttf | 2119352 | `769677aef240bfc3b9965f2b50748075bff885e6c6992fc591a3fb268279f898` |
| Pretendard-Bold.otf | 1576660 | `2e91915fab54df71cc9598ebf608b2bdb54c6fe3c066ac61dff0bc44fca71cc7` |
| Pretendard-OFL.txt | 4418 | `d31ddd9f2bed32fd7e302a205cf2380ba0de6529152d239ef99cfb6f261bfc04` |
