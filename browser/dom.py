"""Playwright DOM scripts used by the listing collector."""

_LISTING_STATE_JS = """() => {
    const root = document.scrollingElement || document.documentElement;
    const candidates = [root, ...document.querySelectorAll('*')].filter((el) => {
        if (!el || !el.clientHeight || el.scrollHeight <= el.clientHeight + 40) return false;
        if (el === root) return true;
        const overflow = getComputedStyle(el).overflowY;
        return overflow === 'auto' || overflow === 'scroll' || overflow === 'overlay';
    });
    const ranked = candidates.map((el) => ({
        el,
        links: el.querySelectorAll('a[href*="/v/"]').length,
        range: el.scrollHeight - el.clientHeight
    })).sort((a, b) => (b.links - a.links) * 100000 + (a.el.clientHeight - b.el.clientHeight) * 100 + (b.range - a.range));
    const target = (ranked[0] && ranked[0].el) || root;
    const top = target.scrollTop || 0;
    const height = target.scrollHeight || root.scrollHeight;
    const client = target.clientHeight || window.innerHeight;
    const anchors = Array.from(document.querySelectorAll('a[href*="/v/"]'));
    const items = anchors.map((a) => {
        let card = a;
        for (let depth = 0; depth < 5; depth += 1) {
            const parent = card.parentElement;
            if (!parent) break;
            const text = (parent.innerText || '').trim();
            const uniqueLinks = new Set(
                Array.from(parent.querySelectorAll('a[href*="/v/"]')).map((link) => link.href)
            ).size;
            if (uniqueLinks > 1 || text.length > 1800) break;
            card = parent;
        }
        return {
            url: a.href,
            text: (card.innerText || a.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 1800)
        };
    });
    const links = items.map((item) => item.url);
    return {
        links,
        items,
        top,
        height,
        client,
        atBottom: top + client >= height - 12,
        targetIsDocument: target === root
    };
}"""


_SCROLL_LISTING_JS = """() => {
    const root = document.scrollingElement || document.documentElement;
    const candidates = [root, ...document.querySelectorAll('*')].filter((el) => {
        if (!el || !el.clientHeight || el.scrollHeight <= el.clientHeight + 40) return false;
        if (el === root) return true;
        const overflow = getComputedStyle(el).overflowY;
        return overflow === 'auto' || overflow === 'scroll' || overflow === 'overlay';
    });
    const ranked = candidates.map((el) => ({
        el,
        links: el.querySelectorAll('a[href*="/v/"]').length,
        range: el.scrollHeight - el.clientHeight
    })).sort((a, b) => (b.links - a.links) * 100000 + (a.el.clientHeight - b.el.clientHeight) * 100 + (b.range - a.range));
    const target = (ranked[0] && ranked[0].el) || root;
    const before = target.scrollTop || 0;
    const amount = Math.max(500, Math.floor((target.clientHeight || window.innerHeight) * 0.78));
    if (target === root) window.scrollBy(0, amount);
    else target.scrollBy(0, amount);
    const top = target.scrollTop || 0;
    const height = target.scrollHeight || root.scrollHeight;
    const client = target.clientHeight || window.innerHeight;
    return {
        moved: top > before,
        top,
        height,
        client,
        atBottom: top + client >= height - 12
    };
}"""


_WAIT_FOR_NEW_LINK_JS = """(known) => {
    const normalize = (value) => value.split('?')[0].split('#')[0];
    return Array.from(document.querySelectorAll('a[href*="/v/"]'))
        .some((a) => !known.includes(normalize(a.href)));
}"""
