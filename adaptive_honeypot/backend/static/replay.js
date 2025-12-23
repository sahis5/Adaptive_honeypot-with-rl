function replayHacker(ip) {
  fetch(`/api/hacker_journey/${ip}`)
    .then(res => res.json())
    .then(steps => {
      let i = 0;

      function next() {
        if (i >= steps.length) return;

        alert(
          `[${i+1}] ${steps[i].attack_type}
Route: ${steps[i].route}
Payload: ${steps[i].payload}`
        );

        i++;
        setTimeout(next, 1200);
      }

      next();
    });
}
