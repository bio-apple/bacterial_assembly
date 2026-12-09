/* Filename-based R1/R2 pairing — keep in sync with web/fastq_pairing.py */
(function (global) {
  const EXT_RE = /\.(fastq\.gz|fq\.gz|fastq|fq)$/i;
  const MATE_R_RE = /^(.*)_(R[12])(?:_001)?$/i;
  const MATE_NUM_RE = /^(.*)_([12])$/;
  const SAMPLE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

  function stripFastqExtension(filename) {
    const name = String(filename || "").trim();
    if (!name || !EXT_RE.test(name)) return null;
    return name.replace(EXT_RE, "");
  }

  function classifyMate(stem) {
    let match = MATE_R_RE.exec(stem);
    if (match) return { key: match[1], mate: match[2].toUpperCase() };
    match = MATE_NUM_RE.exec(stem);
    if (match) return { key: match[1], mate: match[2] === "1" ? "R1" : "R2" };
    return null;
  }

  function defaultSampleId(stem) {
    let cleaned = String(stem || "").replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^[._-]+|[._-]+$/g, "");
    if (!cleaned) cleaned = "sample";
    if (/^[._-]/.test(cleaned)) cleaned = `s${cleaned}`;
    return cleaned.slice(0, 64);
  }

  function sampleIdValid(value) {
    return SAMPLE_RE.test(String(value || ""));
  }

  function isFastqFilename(name) {
    return EXT_RE.test(String(name || ""));
  }

  function inferPairs(filenames) {
    const buckets = new Map();
    const unpaired = [];
    const seen = new Set();

    for (const raw of filenames) {
      const name = String(raw || "").trim();
      if (!name || seen.has(name)) continue;
      seen.add(name);
      const stem = stripFastqExtension(name);
      if (stem == null) {
        unpaired.push(name);
        continue;
      }
      const classified = classifyMate(stem);
      if (!classified) {
        unpaired.push(name);
        continue;
      }
      if (!buckets.has(classified.key)) {
        buckets.set(classified.key, { R1: [], R2: [] });
      }
      buckets.get(classified.key)[classified.mate].push(name);
    }

    const pairs = [];
    const ambiguous = [];
    for (const [key, slots] of buckets.entries()) {
      const r1s = slots.R1;
      const r2s = slots.R2;
      if (r1s.length === 1 && r2s.length === 1) {
        pairs.push({
          sampleId: defaultSampleId(key),
          stem: key,
          r1Name: r1s[0],
          r2Name: r2s[0],
        });
      } else if (r1s.length > 1 || r2s.length > 1) {
        ambiguous.push(...r1s, ...r2s);
      } else {
        unpaired.push(...r1s, ...r2s);
      }
    }

    pairs.sort((a, b) => {
      const bySample = a.sampleId.toLowerCase().localeCompare(b.sampleId.toLowerCase());
      return bySample || a.r1Name.toLowerCase().localeCompare(b.r1Name.toLowerCase());
    });

    const uniqSort = (items) => [...new Set(items)].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
    return {
      pairs,
      unpaired: uniqSort(unpaired),
      ambiguous: uniqSort(ambiguous),
    };
  }

  global.FastqPairing = {
    stripFastqExtension,
    classifyMate,
    defaultSampleId,
    sampleIdValid,
    isFastqFilename,
    inferPairs,
  };
})(window);
