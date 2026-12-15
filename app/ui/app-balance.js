// GD Quiet page script: two columns whose bottoms stay level (Rules and Settings).
// Panels at the bottom of the longer column move to the bottom of the shorter one, and
// move back when the other side grows (a rule added, a fold opened). The panels keep one
// order: the left column top-down, then the right column bottom-up; the split point
// between the columns is what moves.

const balanceBoxes = [];

function balanceSetup(box) {
  const [left, right] = box.children;
  box._seq = [...left.children, ...[...right.children].reverse()];
  box._k = box._k0 = left.children.length;
  balanceBoxes.push(box);
  const ro = new ResizeObserver(() => balanceSoon(box));
  box._seq.forEach((el) => ro.observe(el));
  // Never while you're typing in it (moving a box out from under you saves it early):
  // once you leave it, try again.
  box.addEventListener("focusout", () => setTimeout(() => balanceSoon(box), 50));
}

function balancePlace(box, k) {
  const [left, right] = box.children;
  box._seq.slice(0, k).forEach((el) => left.appendChild(el));
  box._seq.slice(k).reverse().forEach((el) => right.appendChild(el));
}

function balanceSoon(box) {
  if (box._pending) return;
  box._pending = true;
  requestAnimationFrame(() => {
    box._pending = false;
    balance(box);
  });
}

function balance(box) {
  if (box._busy || !box.offsetParent) return;   // (its page isn't showing)
  if (box.contains(document.activeElement) && document.activeElement !== document.body) return;
  const [left, right] = box.children;
  // One column (a narrow window): the panels go back where they started.
  if (right.offsetTop > left.offsetTop + 10) {
    if (box._k !== box._k0) {
      balancePlace(box, box._k0);
      box._k = box._k0;
    }
    return;
  }
  box._busy = true;
  try {
    const gap = () => Math.abs(left.offsetHeight - right.offsetHeight);
    let k = box._k;
    let best = gap();
    if (best < 24) return;
    for (let tries = 0; tries < box._seq.length; tries++) {
      const next = k + (left.offsetHeight > right.offsetHeight ? -1 : 1);
      if (next < 1 || next > box._seq.length - 1) break;
      balancePlace(box, next);
      const now = gap();
      if (now + 1 < best) {
        best = now;
        k = next;
      } else {
        balancePlace(box, k);
        break;
      }
    }
    box._k = k;
  } finally {
    box._busy = false;
  }
}

function balanceBind() {
  document.querySelectorAll("[data-balance]").forEach(balanceSetup);
  window.addEventListener("resize", () => balanceBoxes.forEach(balanceSoon));
}

function balanceShown() {
  balanceBoxes.forEach(balanceSoon);
}
