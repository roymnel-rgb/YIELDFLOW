# YieldFlow on an Android phone: assessment (2026-12-19)

Not built yet. This page sets out what a phone could do, what each route would
risk, and what is recommended. Every option stays at $0.

## The starting point

YieldFlow's brain runs on the laptop: the database, the product files, the
local AI and the Control Center (`yieldflow center`). The laptop is not always
on. Only the store (checkout, downloads, webhooks) runs in the cloud, on
Cloudflare's free plan. So a phone can only:

1. **be told** about things (notifications pushed out from the laptop), or
2. **look at and press buttons on** the laptop's Control Center while the
   laptop is on and the phone can reach it.

The Control Center can approve products, publish to the own store, change
prices and start or stop work. Anyone who reaches it can do the same. That is
the main security question.

## Options

| Option | What it gives | Cost | Main risk | Verdict |
|---|---|---|---|---|
| **A. Phone notifications** via [ntfy](https://ntfy.sh) (open-source, free Android app) | "2 products wait for your approval", "new sale", "YieldFlow stopped: needs you". Tap opens nothing sensitive. | $0 | ntfy.sh topic names are public, so anyone who guesses the topic can read the messages ([ntfy terms](https://docs.ntfy.sh/terms/), updated 2026-12-13). Delivery is "best effort", with no guarantee. | **Recommended first.** Outbound only: nothing on the laptop is opened to the network. Use a long random topic name and keep messages free of money amounts, titles and links. |
| **B. Control Center on the phone over home Wi-Fi** | The same page in the phone's browser, with a phone layout: status, approvals, PDF preview. A home-screen shortcut works. | $0 | Anyone on the same Wi-Fi could reach it, and the traffic is plain HTTP, which can be sniffed on shared Wi-Fi. Works only at home with the laptop on. | **Possible later, opt-in.** Off by default. Needs a one-time pairing code shown on the laptop, a separate phone token that can be revoked, and read-only plus approve/reject only (no start/stop, prices or publishing). Never on public or guest Wi-Fi. |
| **C. Installable web app (PWA)** | An app icon and full-screen view. | $0 | Android only treats it as a real installable app over HTTPS. The laptop on home Wi-Fi has no trusted certificate, so in practice this is the same as B with a shortcut. | Not worth doing separately. |
| **D. Reach it from anywhere** with Tailscale | B, but away from home. | $0 on Personal | Tailscale's free Personal plan is "only suitable for non-commercial use" ([pricing FAQ](https://tailscale.com/kb/1251/pricing-faq)). YieldFlow is a business, so this route breaks the terms. | **No.** |
| **E. Reach it from anywhere** with Cloudflare Tunnel + Access | B from anywhere, behind a Cloudflare login. | $0 (free Zero Trust plan) | A control panel that can approve publishing becomes reachable from the internet. A wrong Access rule would expose it. | **Not now.** Revisit only if approvals away from home turn out to matter. |
| **F. Port-forward the router** | Same as E | $0 | Exposes the laptop directly to the internet. | **Never.** |
| **G. Native Android app** | A Play Store app | Google Play charges a **$25 one-time** developer fee ([Google](https://support.google.com/googleplay/android-developer/answer/6112435)) | Upfront spend breaks the $0 rule. Sideloading an APK avoids the fee but adds a second codebase to maintain, and Android's new developer-verification rules make sideloading harder. | **No.** A web page does the same job. |

## Recommendation

1. **Build A (ntfy notifications) next.** It is off by default and needs one
   owner step: install the free ntfy app and subscribe to the topic YieldFlow
   prints. YieldFlow sends at most a few messages a day: new approvals waiting,
   a real sale (with no amount), a job that needs him, YieldFlow paused itself.
   The topic name lives in `secrets.toml`, never in the repository.
2. **Then, if he wants to approve from the sofa,** build B as an opt-in
   `yieldflow center --phone` mode, limited as described above.
3. **Don't** expose YieldFlow to the internet, use Tailscale's free plan for
   business, or make a Play Store app.

The Control Center page already adapts to narrow screens, so B mostly means
adding the pairing and the restricted phone token, not a new interface.
