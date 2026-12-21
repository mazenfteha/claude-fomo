/* Claude FOMO · page behaviour. Plain script, no dependencies, no tracking.
   1. Hero sequence  2. Sticky header + Install button  3. Scroll reveals
   4. Chat moment    5. Copy buttons                   6. Quiz */
(() => {
  const still = /[?&]still\b/.test(location.search); // used only to capture review frames
  const reduce = still || matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (still) document.documentElement.classList.add('still');
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const wait = ms => new Promise(r => setTimeout(r, reduce ? 0 : ms));
  const copyKeys = /Mac|iPhone|iPad/.test(navigator.userAgent) ? 'Press ⌘C' : 'Press Ctrl+C';
  const live = $('#live');
  const say = t => { live.textContent = ''; setTimeout(() => { live.textContent = t; }, 30); };

  /* 1 · Hero: sheet settles, highlighter sweeps, notes write in one after another */
  const hero = async () => {
    document.body.classList.add('is-ready');
    await wait(500);
    $$('.sheet .mk').forEach(m => m.classList.add('is-on'));
    for (const n of $$('.note')) {
      await wait(450);
      n.classList.add('is-on');
      $$('.hand-write', n).forEach(h => h.classList.add('is-on'));
    }
  };
  if (document.readyState === 'complete') hero(); else addEventListener('load', hero);

  /* 2 · Header: hairline once scrolled; "Install" appears once the hero install box is out of view */
  const top = $('#top');
  const navInstall = $('.nav-install');
  addEventListener('scroll', () => top.classList.toggle('is-scrolled', scrollY > 8), { passive: true });
  const heroInstall = $('#install');
  const endSec = $('#install-end');
  let heroGone = false, endShown = false;
  const syncInstall = () => {
    const on = heroGone && !endShown;
    top.classList.toggle('show-install', on);
    navInstall.tabIndex = on ? 0 : -1;
    navInstall.setAttribute('aria-hidden', String(!on));
  };
  new IntersectionObserver(([e]) => { heroGone = !e.isIntersecting && e.boundingClientRect.top < 0; syncInstall(); }).observe(heroInstall);
  new IntersectionObserver(([e]) => { endShown = e.isIntersecting; syncInstall(); }, { threshold: .2 }).observe(endSec);

  /* 3 · Reveal on scroll, once */
  const revealer = new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting) { e.target.classList.add('is-in'); revealer.unobserve(e.target); }
  }), { threshold: .15, rootMargin: '0px 0px -40px 0px' });
  $$('.reveal').forEach(el => reduce ? el.classList.add('is-in') : revealer.observe(el));

  /* 4 · Chat moment: question, typing dots, the reply, then the handwritten note */
  const chat = $('#chat');
  const playChat = async () => {
    const [them, typing, you, note] = [$('.them', chat), $('.typing', chat), $('.you', chat), $('.fomo', chat)];
    them.classList.add('is-on');
    await wait(900);
    if (!reduce) typing.classList.add('is-on');
    await wait(1300);
    typing.classList.remove('is-on');
    you.classList.add('is-on');
    await wait(600);
    note.classList.add('is-on');
  };
  const chatObs = new IntersectionObserver(([e]) => { if (e.isIntersecting) { chatObs.disconnect(); playChat(); } }, { threshold: .5 });
  chatObs.observe(chat);

  /* 5 · Copy: button turns green with a drawn tick, the row flashes the highlighter, screen readers hear "Copied" */
  document.addEventListener('click', async e => {
    const b = e.target.closest('[data-copy]');
    if (!b) return;
    let ok = true;
    try { await navigator.clipboard.writeText(b.dataset.copy); }
    catch {
      ok = false; // old browsers or blocked clipboard: select the text so the visitor can press Cmd/Ctrl+C
      const code = b.closest('.row')?.querySelector('code');
      if (code) { const r = document.createRange(); r.selectNodeContents(code); getSelection().removeAllRanges(); getSelection().addRange(r); }
    }
    const lbl = $('.lbl, .hint', b);
    b.classList.add('is-copied');
    if (lbl) { lbl.dataset.was ??= lbl.textContent; lbl.textContent = ok ? 'Copied' : copyKeys; }
    const row = b.closest('.row');
    if (row && !reduce) { row.classList.add('flash'); requestAnimationFrame(() => requestAnimationFrame(() => row.classList.remove('flash'))); }
    say(ok ? 'Copied to clipboard' : 'Command selected. Press Command C or Control C to copy.');
    clearTimeout(b._t);
    b._t = setTimeout(() => { b.classList.remove('is-copied'); if (lbl) lbl.textContent = lbl.dataset.was; }, 1600);
  });

  /* 6 · Quiz: the four real questions from the example lesson (repo: examples/entry.example.json) */
  const Q = [
    { type: 'Predict', q: 'A member earned 200 points on a $100 order, spent 150 of them, then gets a $50 refund. What happens to their points?',
      opts: ['Balance goes to −50 until they earn more', '50 are reversed, 50 are noted as unrecovered, balance is 0', 'Nothing, because the points were already spent'], right: 1,
      a: 'Half the order was refunded, so 100 points should go back. The balance is only 50, so 50 are reversed, 50 are stored as unrecovered_points, and the balance ends at 0.',
      file: 'app/Points/RefundOrderPoints.php' },
    { type: 'Why', q: 'Why does a refund add a ledger row instead of lowering points_balance?',
      opts: ['So every change to a balance keeps a row that says why and which order caused it', 'Because inserting a row is faster than updating one', 'Because Stripe webhooks can’t update existing rows'], right: 0,
      a: 'The ledger is append-only, so every change to a balance has a row that says why. Editing the number would lose that history and break finance reconciliation.',
      file: 'app/Points/PointsBalance.php' },
    { type: 'Where', q: 'What stops a retried refund webhook from taking the points back twice?',
      opts: ['A Redis lock around the webhook handler', 'A check in PHP for an existing row before inserting', 'A unique index on points_ledger.source_refund_id'], right: 2,
      a: 'The unique index. The second insert fails with a duplicate-key error, and the webhook controller treats that as already handled. A check in PHP alone races when two workers pick up the retries together.',
      file: 'database/migrations/…_add_refund_columns_to_points_ledger.php' },
    { type: 'Trap', q: 'A member refunds the order that got them to Gold. Do they drop back to Silver?',
      opts: ['Yes, the tier is recalculated on every refund', 'No, tiers read lifetime earned points, which a refund doesn’t change', 'Only if their balance falls below the Gold threshold'], right: 1,
      a: 'No. TierCalculator reads lifetime earned points. Downgrading on refund needs a product rule that doesn’t exist yet, so it’s deferred to LOY-231.',
      file: 'app/Tiers/TierCalculator.php' }
  ];
  const card = $('#qcard'), tag = $('#q-tag'), text = $('#q-text'), opts = $('#q-opts'), explain = $('#q-explain'),
        answer = $('#q-answer'), file = $('#q-file'), next = $('#q-next'), done = $('#q-done'), dots = $('#q-dots');
  let i = 0, results = [];
  const drawDots = () => {
    dots.innerHTML = Q.map((_, k) => `<i class="${results[k] === true ? 'ok' : results[k] === false ? 'no' : k === i ? 'now' : ''}"></i>`).join('');
  };
  const show = k => {
    i = k;
    const d = Q[k];
    tag.textContent = `${d.type} · question ${k + 1} of ${Q.length}`;
    text.textContent = d.q;
    opts.innerHTML = '';
    d.opts.forEach((o, n) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'opt'; b.textContent = o;
      if (n === d.right) b.dataset.right = '';
      opts.append(b);
    });
    explain.hidden = true; done.hidden = true;
    text.hidden = false; opts.hidden = false;
    card.classList.remove('swap'); void card.offsetWidth; if (k > 0) card.classList.add('swap');
    drawDots();
  };
  opts.addEventListener('click', e => {
    const b = e.target.closest('.opt');
    if (!b || b.disabled) return;
    const right = b.hasAttribute('data-right');
    results[i] = right;
    $$('.opt', opts).forEach(o => { o.disabled = true; if (o.hasAttribute('data-right')) o.classList.add('right'); });
    if (!right) b.classList.add('wrong');
    answer.textContent = (right ? 'Right. ' : 'Not quite. ') + Q[i].a;
    file.textContent = Q[i].file;
    next.innerHTML = i < Q.length - 1 ? 'Next question <span aria-hidden="true">→</span>' : 'See your score <span aria-hidden="true">→</span>';
    explain.hidden = false;
    drawDots();
    next.focus({ preventScroll: true });
  });
  next.addEventListener('click', () => {
    if (i < Q.length - 1) { show(i + 1); $('.opt', opts).focus({ preventScroll: true }); return; }
    const score = results.filter(Boolean).length;
    text.hidden = true; opts.hidden = true; explain.hidden = true; done.hidden = false;
    tag.textContent = 'Your score';
    $('#q-score').textContent = `${score} of ${Q.length}`;
    $('#q-msg').textContent = score === Q.length
      ? 'Clean sweep, on someone else’s code. Now imagine these questions about yours.'
      : 'Not bad for code you’ve never seen. The point is the same questions about yours, after every session.';
    drawDots();
    $('#q-restart').focus({ preventScroll: true });
  });
  $('#q-restart').addEventListener('click', () => { results = []; show(0); $('.opt', opts).focus({ preventScroll: true }); });
  show(0);
})();
