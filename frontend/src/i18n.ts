export type Lang = "en" | "hi";

const en = {
  brandTag: "Saathi Insurance (a demo insurer): ten policies, and how each one changes when your life does",
  appTagline: "Insurance that keeps up with your life",
  footer: "ClaimSaathi · A demonstration insurer: the policies, prices and documents are illustrative, not real insurance contracts.",
  nav_home: "Home",
  nav_products: "Our policies",
  nav_policies: "My policies",
  nav_update: "Update a policy",
  nav_journey: "Policy stories",
  nav_plans: "Health plans",
  nav_rules: "Health policy rules",
  nav_protect: "Protect your cover",
  disclaimer: "A demonstration: the products, prices and rules are illustrative, based on public Indian insurance rules. Not insurance advice.",
  insurerPays: "Insurer pays",
  youPay: "You pay",
  totalBill: "Total bill",
  discountStat: "Hospital discount",
  // Page headings
  title_products: "Our policies: what each one covers, what it costs, and who gains",
  title_policies: "My policies: every version, document and renewal",
  title_update: "Update a policy: your life changed, so should your cover",
  title_journey: "Policy stories: years of a policy, worked out live",
  title_plans: "Health plans: defined by the insurer, bought by the customer",
  title_rules: "Health policy rules: what is covered, when you can claim, and what a change does",
  title_protect: "Protect your cover: declare it right, and never leave a gap",
  rulesUsed: "Rules used by the app, with their dates and sources",
};

type Strings = typeof en;

const hi: Strings = {
  brandTag: "साथी इंश्योरेंस (डेमो बीमा कंपनी): दस पॉलिसी, और ज़िंदगी बदलने पर हर पॉलिसी कैसे बदलती है",
  appTagline: "बीमा जो आपकी ज़िंदगी के साथ चले",
  footer: "ClaimSaathi · एक डेमो बीमा कंपनी: पॉलिसी, प्रीमियम और दस्तावेज़ उदाहरण के लिए हैं, असली बीमा अनुबंध नहीं।",
  nav_home: "होम",
  nav_products: "हमारी पॉलिसी",
  nav_policies: "मेरी पॉलिसी",
  nav_update: "पॉलिसी बदलें",
  nav_journey: "पॉलिसी की कहानियाँ",
  nav_plans: "स्वास्थ्य प्लान",
  nav_rules: "स्वास्थ्य पॉलिसी के नियम",
  nav_protect: "कवर सुरक्षित रखें",
  disclaimer: "यह एक डेमो है: पॉलिसी, प्रीमियम और नियम उदाहरण के लिए हैं, भारत के सार्वजनिक बीमा नियमों पर आधारित। यह बीमा सलाह नहीं है।",
  insurerPays: "बीमा कंपनी देगी",
  youPay: "आप देंगे",
  totalBill: "कुल बिल",
  discountStat: "अस्पताल की छूट",
  title_products: "हमारी पॉलिसी: क्या कवर है, कितना प्रीमियम, और किसे क्या फ़ायदा",
  title_policies: "मेरी पॉलिसी: हर वर्ज़न, दस्तावेज़ और रिन्यूअल",
  title_update: "पॉलिसी बदलें: ज़िंदगी बदली है, तो कवर भी बदलें",
  title_journey: "पॉलिसी की कहानियाँ: कई साल की पॉलिसी, अभी गणना करके",
  title_plans: "स्वास्थ्य प्लान: बीमा कंपनी तय करती है, ग्राहक ख़रीदता है",
  title_rules: "स्वास्थ्य पॉलिसी के नियम: क्या कवर है, क्लेम कब कर सकते हैं, और बदलाव का असर",
  title_protect: "कवर सुरक्षित रखें: सही जानकारी दें, और कवर में कोई अंतराल न आने दें",
  rulesUsed: "ऐप में इस्तेमाल नियम, उनकी तारीख़ों और स्रोतों के साथ",
};

export type StringKey = keyof Strings;

export const strings: Record<Lang, Strings> = { en, hi };

export function translate(lang: Lang, key: string): string {
  const table = strings[lang] as Record<string, string>;
  return table[key] ?? (strings.en as Record<string, string>)[key] ?? key;
}
