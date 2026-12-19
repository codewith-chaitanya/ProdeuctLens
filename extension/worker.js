// Runs only when the user clicks the action. Never reads cookies, form fields or browsing history.
function readProduct() {
  if (!["http:", "https:"].includes(location.protocol) ||
      document.querySelector('form[action*="captcha"],#challenge-form,.anomaly-modal') ||
      /captcha|access denied|just a moment|robot check/i.test(document.title)) return null;
  const data = {url: location.origin + location.pathname, meta: {}, json_ld: [], visible: ""};
  for (const el of document.querySelectorAll('meta[property][content]')) {
    const key = el.getAttribute("property");
    if (/^(og:(title|description|image|type)|product:price:(amount|currency))$/.test(key))
      data.meta[key] = el.content.slice(0, 2000);
  }
  // Whitelist product keys to avoid including reviews, user details and unrelated graph nodes.
  const allowed = new Set(["@type","name","description","brand","productID","productId","sku","mpn","model","gtin","gtin8","gtin12",
    "gtin13","gtin14","image","contentUrl","url","size","weight","material","color","category","offers",
    "price","lowPrice","highPrice","priceCurrency","availability","additionalProperty","propertyID",
    "value","ingredients","hasVariant","priceValidUntil"]);
  function project(v, depth = 0) {
    if (depth > 7) return undefined;
    if (Array.isArray(v)) return v.slice(0,24).map(x => project(x, depth+1));
    if (!v || typeof v !== "object") return typeof v === "string" ? v.slice(0,4000) : v;
    return Object.fromEntries(Object.entries(v).filter(([k]) => allowed.has(k))
      .map(([k,x]) => [k,project(x,depth+1)]));
  }
  function visit(v) {
    if (!v || typeof v !== "object" || data.json_ld.length >= 12) return;
    if (Array.isArray(v)) return v.forEach(visit);
    if ([v["@type"]].flat().some(t => /(^|\/)(Product|ProductGroup|IndividualProduct)$/i.test(t)))
      data.json_ld.push(JSON.stringify(project(v)));
    else { visit(v["@graph"]); visit(v.mainEntity); }
  }
  for (const el of document.querySelectorAll('script[type="application/ld+json"]')) {
    try { visit(JSON.parse(el.textContent)); } catch { /* skip malformed markup */ }
  }
  const container = document.querySelector('[itemtype$="/Product"],[data-product-details],.product-info,.product-details');
  if (container) {
    const lines = container.innerText.split("\n").map(x => x.trim()).filter(x =>
      /^(ingredients:|model:|brand:|warranty:|net quantity:|claim:|(?:m\.?r\.?p\.?|sale price|price)\s*:?\s*(?:₹|INR|Rs)|\d+% off$)/i.test(x));
    const name = container.querySelector("h1")?.innerText;
    if (name) lines.unshift("Name: " + name);
    data.visible = lines.join("\n").slice(0,6000);
  }
  return data;
}

async function submitCapture(data) {
  if (!data) throw new Error("No permitted product page");
  const response = await fetch("http://127.0.0.1:8000/capture/browser", {
    method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(data),
    credentials: "omit", redirect: "error"
  });
  if (!response.ok) throw new Error("Capture declined (HTTP " + response.status + ")");
  const {id} = await response.json();
  await chrome.storage.local.set({lastRunId:id});
  return id;
}

chrome.action.onClicked.addListener(async tab => {
  try {
    const [capture] = await chrome.scripting.executeScript({target:{tabId:tab.id}, func:readProduct});
    const id = await submitCapture(capture.result);
    await chrome.action.setBadgeText({tabId:tab.id,text:"OK"});
    await chrome.action.setTitle({tabId:tab.id,title:"Saved research ID " + id});
  } catch (e) {
    await chrome.action.setBadgeText({tabId:tab.id,text:"!"});
    await chrome.action.setTitle({tabId:tab.id,title:"ProductLens: " + e.message});
  }
});
