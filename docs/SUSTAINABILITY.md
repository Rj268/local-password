# Supporting Local Password

Local Password is free, open source, and made by one maintainer. Donations
pay for the things that make it safer to install and easier to trust: code
signing, store accounts, and an independent security review.

## How to help

- **PayPal:** [paypal.me/rjsamuelii](https://paypal.me/rjsamuelii), any amount.
- **Bitcoin:** `1JfEq76mTfXX1JNNqjntmn74WQFYCfviUD`. Check the whole address in your wallet
  before you send.
- **Lightning:** `preciseoath789@walletofsatoshi.com`, any amount, from any Lightning wallet.
- **Without money:** report bugs, try the browser extension in Brave, check
  the Spanish texts, or review the code and the
  [security notes](../SECURITY.md).

## What stays the same, whether you give or not

- Everyone gets the same app. Donors get no extra features, badges, or names
  shown in the app.
- No ads, analytics, or tracking, now or to raise money. The apps never check
  whether you donated; there is nothing to check against.
- Security fixes and features are never held back for payment.
- The source stays under the [MIT License](../LICENSE).

A PayPal donation happens on PayPal's website, under PayPal's privacy
statement. A Bitcoin payment is recorded on the public blockchain, where
anyone can see the amount and the sending address. A Lightning payment is
received by Wallet of Satoshi on the maintainer's behalf and is not recorded on
the public blockchain. Local Password itself never learns who donates.

## What the money pays for

Prices as listed by each provider on 1 December 2026. Taxes and currency
conversion vary by country.

| Cost | Price | Why | Paid yet |
| --- | --- | --- | --- |
| [Apple Developer Program](https://developer.apple.com/programs/) | US$99 a year | Developer ID signing and notarization, so macOS opens the app without a warning, and the iPhone app in the App Store | Yes |
| [Certum Open Source Code Signing](https://shop.certum.eu/code-signing.html) | €25–€69 a year (€49 in the cloud) | Signed Windows builds, so SmartScreen learns the publisher | No |
| [Google Play](https://support.google.com/googleplay/android-developer/answer/6112435) registration | US$25 once | Publishing the Android app on Play | Yes |
| [Chrome Web Store](https://github.com/GoogleChrome/webstore-docs/blob/master/publish.md) registration | US$5 once | Publishing the browser extension for Chrome, Brave, and Edge | Yes |
| Firefox Add-ons, [Microsoft Store](https://learn.microsoft.com/en-us/windows/apps/publish/whats-new-individual-developer), Zapstore | Free | — | — |
| Independent security review | See below | A published audit of the vault format and the apps | No |

The recurring minimum is about US$99 plus €49 a year. Windows signing may
cost nothing instead:

- The [SignPath Foundation](https://signpath.org/) signs open-source builds
  for free once it has checked that they come from the public repository. The
  publisher shown is SignPath Foundation. The project applied in December 2026
  and was declined for now, because the Foundation wants projects with more
  public visibility (stars, contributors, articles, discussions); it can
  reapply once Local Password is more widely used.
- The Microsoft Store [signs the MSIX packages it distributes](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options),
  which covers Store copies but not GitHub downloads.
- [Azure Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/how-to-change-sku)
  costs US$9.99 a month, but Microsoft offers it to individual developers only
  in the United States and Canada.

For the review, the [Open Technology Fund's Security Lab](https://www.opentech.fund/labs/security-lab/)
pays for audits of privacy and internet-freedom tools that are accepted;
an engagement is about 80 hours of an auditor's time and the report is
published. Applying there comes first. Paying for an audit directly, for
example through [OSTIF](https://ostif.org/get-an-audit/), typically costs
US$30,000–200,000, which donations are unlikely to cover soon.

## Paid convenience builds: not decided

The project may later sell signed store copies alongside the free builds.
Nothing has been decided. Either way the paid copy would be the same app,
built from the same source, with no licence check in the code.

| | Everything free, donations only | Free downloads, plus a paid store copy |
| --- | --- | --- |
| Where it is free | Everywhere | GitHub and Zapstore |
| Where it costs money | Nowhere | Microsoft Store and Google Play |
| Windows signing | The Certum open-source certificate works | Certum revokes that certificate if it signs software that is sold, so GitHub downloads need a standard certificate, which costs more; the Microsoft Store signs the MSIX packages it distributes |
| Work for the maintainer | Least | Store payment profiles, refunds, more support |
| Income | Only donations | Donations plus sales, after the store's share |

## Store rules that shape this

- **Google Play.** Play's [payments policy](https://support.google.com/googleplay/android-developer/answer/10281818)
  allows a link to an outside payment only in narrow cases, and Play has
  removed donation links from open-source apps. So the Android app and its
  Play listing have no donation link; this page and the website do. The iPhone
  app and its App Store listing have none either.
- **Firefox Add-ons.** The listing's Contributions URL is the PayPal link.
- **Chrome Web Store.** There is no contributions field; the description does
  not ask for donations.
- **GitHub.** `.github/FUNDING.yml` shows the Sponsor button on the repository,
  with the PayPal link and this page.

Where each link appears: this page, the README, the website, and Settings >
About in the desktop app. The browser extension and the phone apps have none.
