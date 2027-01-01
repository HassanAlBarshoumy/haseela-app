# حصيلة — مستودع التنزيلات

الكود الفعلي في المستودع الخاص `HassanAlBarshoumy/haseela`. هذا المستودع للتنزيلات وبناء الـCI فقط.
The app source is the private repo; this repository holds the downloads and the CI.

## قاعدة إلزامية: كل تعديل كود يبدأ من فهرس GitNexus
## Mandatory rule: every code change starts from the GitNexus index

الكود الفعلي في المستودع الخاص `HassanAlBarshoumy/haseela`. الفهرس يُبنى هنا ويُنشر كـartifact، والخطوات تُنفَّذ داخل نسخة الكود الخاص:
The app source lives in the private repo `HassanAlBarshoumy/haseela`. The index is built here and published as an artifact; the steps below run inside that private checkout:

1. حدّث الفهرس: `bash scripts/gitnexus-index.sh --repo <path-to-private-checkout>`.
2. استعلم عن الرمز: `bash scripts/gitnexus-lookup.sh <symbol> --file <path>` من داخل نسخة الكود الخاص.
3. اقرأ `risk` والنداءات والتدفقات. لو `HIGH` أو `CRITICAL` أو `UNKNOWN`، راجع النداءات بنفسك وأكّد بـ`grep -rn`.
4. سجّل سطر `record: ...` في وصف التغيير أو رسالة الكوميت.

ممنوع تعديل رمز قبل تشغيل الخطوة 2، وممنوع اعتبار `impact` الصفري دليلًا على عدم الاستخدام.
لا تُعدّل أي workflow آخر هنا لأجل هذا الفهرس، ولا ترفع الكود الخاص في أي log أو artifact.
