// Quarter page (index.html): after Back or a reload, put the reader on the card
// they were reading. The browser can't do it alone, because cards that haven't
// been drawn only have a guessed height (.est-card in style.css). A file, not
// an inline script, so the CSP can block inline scripts.
(function () {
    // One saved place per quarter page, kept until the tab is closed.
    var key = 'place:' + location.pathname + location.search;

    function cardsIn(selector) {
        return Array.from(document.querySelectorAll(selector + ' .est-card'));
    }

    // Leaving the page (a link, Back, reload): save the first card on screen.
    window.addEventListener('pagehide', function () {
        // Open months only: cards in a collapsed month aren't on screen.
        var card = cardsIn('.month-box[open]').find(function (c) {
            return c.getBoundingClientRect().bottom > 0;
        });
        var place = null;
        if (card) {
            // Counted within its month, as other months may not be loaded next time.
            var month = card.closest('.month-box').id;
            place = { month: month, card: cardsIn('#' + month).indexOf(card), top: card.getBoundingClientRect().top };
        }
        try { sessionStorage.setItem(key, JSON.stringify(place)); } catch (e) {}
    });

    // 'navigate' is a fresh visit, which starts where the browser puts it.
    if (performance.getEntriesByType('navigation')[0].type === 'navigate') return;
    window.addEventListener('load', function () {
        var place = null;
        try { place = JSON.parse(sessionStorage.getItem(key)); } catch (e) {}
        // No card if nothing was saved, or its month isn't loaded this time.
        var card = place && cardsIn('#' + place.month)[place.card];
        if (!card) return;
        card.scrollIntoView();
        // Drawing the cards around it can move it, so adjust on the next frame.
        requestAnimationFrame(function () {
            window.scrollBy(0, card.getBoundingClientRect().top - place.top);
        });
    });
}());
