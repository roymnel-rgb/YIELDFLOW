# Copy-and-paste helper

`yieldflow paste <product>` opens a small window that stays above the browser. Each click puts the next field (title, price, description, file locations, cover, tags) on the clipboard, and the owner pastes it into the form himself. At the end he can paste the Payhip link to record it.

The Control Center does the same without a separate window: **Marketplaces** tab, **Your turn**, one **Copy** button for each field (added 2026-12-28). It also covers Amazon KDP and Google Play Books.

## Why not a typing macro

The owner asked for a macro that types into his signed-in browser. Terms checked 2026-12-19:

| Site | What the terms say | Typing macro | Paste helper | Official API for products |
|---|---|---|---|---|
| Ko-fi ([terms](https://more.ko-fi.com/terms), July 2026) | "Bots or other automatic means must not be used to interact with Ko-fi" | **Not allowed** | Our reading: fine, a person does every step on the site | None found |
| Payhip ([terms](https://payhip.com/terms), February 2018) | No clause on automation, but its security refused our automated browser | Not forbidden in writing, not clearly welcome | Fine | No (coupons and licence keys only) |
| Gumroad ([terms](https://gumroad.com/terms), December 2026) | Bans automated scraping and bypassing security, and uses "not expressly permitted" | Not expressly permitted | Fine | **Yes** ([API](https://gumroad.com/api)): creates products, uploads files and covers |

Not being detected is not the same as being allowed. A macro would look like a person, but the rules would still apply, and the owner's account carries the risk. Blind typing can also land in the wrong field.
