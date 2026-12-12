const words = {
    en: ["plus", "minus", "times", "divided by", "equals", "over", "to the power of", "square root of", "subscript", "squared", "cubed"],
    hi: ["जोड़", "घटा", "गुणा", "भाग", "बराबर", "बटा", "की घात", "का वर्गमूल", "नीचे", "का वर्ग", "का घन"],
    es: ["más", "menos", "por", "dividido entre", "igual a", "sobre", "elevado a", "raíz cuadrada de", "subíndice", "al cuadrado", "al cubo"],
    fr: ["plus", "moins", "fois", "divisé par", "égale", "sur", "à la puissance", "racine carrée de", "indice", "au carré", "au cube"],
    de: ["plus", "minus", "mal", "geteilt durch", "gleich", "durch", "hoch", "Quadratwurzel aus", "Index", "zum Quadrat", "hoch drei"],
    pt: ["mais", "menos", "vezes", "dividido por", "igual a", "sobre", "elevado a", "raiz quadrada de", "índice", "ao quadrado", "ao cubo"],
};

function sayMath(node, w) {
    const name = node.localName;
    if (name === "annotation" || name === "annotation-xml") return "";
    const parts = Array.from(node.children, child => sayMath(child, w));
    if (name === "mfrac") return parts.join(" " + w[5] + " ");
    if (name === "msup") {
        if (parts[1] === "2" || parts[1] === "3") return parts[0] + " " + w[Number(parts[1]) + 7];
        return parts.join(" " + w[6] + " ");
    }
    if (name === "msqrt") return w[7] + " " + parts.join(" ");
    if (name === "msub") return parts.join(" " + w[8] + " ");
    if (name === "mo") {
        const symbol = node.textContent.trim();
        return ({"+": w[0], "−": w[1], "-": w[1], "×": w[2], "·": w[2], "÷": w[3], "=": w[4]})[symbol] ?? symbol;
    }
    return parts.length ? parts.filter(Boolean).join(" ") : node.textContent;
}

function readableText(node, dictionary) {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent;
    if (node.nodeType !== Node.ELEMENT_NODE) return "";
    if (node.matches(".katex")) {
        const math = node.querySelector("math");
        return math ? " " + sayMath(math, dictionary) + " " : node.innerText;
    }
    const text = Array.from(node.childNodes, child => readableText(child, dictionary)).join("");
    return node.matches("p,li,h1,h2,h3,.katex-display") ? text + ". " : text;
}

export default function ({parentElement, data}) {
    const button = parentElement.querySelector("button");
    const status = parentElement.querySelector("small");
    const synth = window.speechSynthesis;
    if (!synth || !window.SpeechSynthesisUtterance) {
        button.disabled = true;
        status.textContent = "Read-aloud is unavailable in this browser.";
        return;
    }
    let current;
    function toggle() {
        if (current && (synth.speaking || synth.pending)) {
            synth.cancel();
            current = null;
            button.textContent = "Listen";
            return;
        }
        const body = document.querySelector(
            '.st-key-assistant_' + data.index + ' [data-testid="stMarkdownContainer"]'
        );
        if (!body) return;
        const lang = data.language || (/\p{Script=Devanagari}/u.test(body.textContent) ? "hi" : "en");
        const prefix = lang.split("-")[0];
        const text = readableText(body, words[prefix] || words.en).replace(/\s+/g, " ").trim();
        if (!text) return;
        synth.cancel();
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = lang === "hi-Latn" ? "hi-IN" : lang;
        const voices = synth.getVoices();
        const voice = voices.find(voice => voice.lang.toLowerCase() === utterance.lang.toLowerCase()) ||
            voices.find(voice => voice.lang.toLowerCase().split(/[-_]/)[0] === prefix);
        if (voice) utterance.voice = voice;
        current = utterance;
        status.textContent = "";
        button.textContent = "Stop";
        utterance.onend = () => {
            if (current !== utterance) return;
            current = null;
            button.textContent = "Listen";
        };
        utterance.onerror = event => {
            if (current !== utterance) return;
            utterance.onend();
            if (event.error !== "interrupted" && event.error !== "canceled") {
                status.textContent = "Read-aloud is unavailable. Check your browser’s installed voices.";
            }
        };
        synth.speak(utterance);
    }
    button.addEventListener("click", toggle);
    return () => button.removeEventListener("click", toggle);
}
