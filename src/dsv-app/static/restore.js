// Quarter page (index.html): after Back, put the reader on the card they left
// from. The browser can't do it alone, because cards that haven't been drawn
// only have a guessed height (.est-card in style.css). A file, not an inline
// script, so the CSP can block inline scripts.
(function () {
    function cards() { return Array.from(document.querySelectorAll('.est-card')); }

    // Opening a restaurant: note which card, and where it was on the screen.
    document.addEventListener('click', function (e) {
        var link = e.target.closest('.est-link');
        if (!link) return;
        var card = link.closest('.est-card');
        history.replaceState({ card: cards().indexOf(card), top: card.getBoundingClientRect().top }, '');
    });

    if (!history.state || performance.getEntriesByType('navigation')[0].type !== 'back_forward') return;
    history.scrollRestoration = 'manual';
    window.addEventListener('load', function () {
        var card = cards()[history.state.card];
        if (!card) return;
        card.scrollIntoView();
        // Drawing the cards around it can move it, so adjust on the next frame.
        requestAnimationFrame(function () {
            window.scrollBy(0, card.getBoundingClientRect().top - history.state.top);
        });
    });
}());
