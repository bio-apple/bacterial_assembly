/* Resumable FASTQ upload client: chunked PUT, SHA-256, upload sessions. */
(function (global) {
  function rotr(value, bits) {
    return ((value >>> bits) | (value << (32 - bits))) >>> 0;
  }

  function Sha256() {
    this.h = new Uint32Array([
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ]);
    this.k = new Uint32Array([
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ]);
    this.block = new Uint8Array(64);
    this.blockLength = 0;
    this.bytes = 0;
  }

  Sha256.prototype.compress = function compress(block) {
    const w = new Uint32Array(64);
    for (let i = 0; i < 16; i += 1) {
      const j = i * 4;
      w[i] = ((block[j] << 24) | (block[j + 1] << 16) | (block[j + 2] << 8) | block[j + 3]) >>> 0;
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = this.h[0];
    let b = this.h[1];
    let c = this.h[2];
    let d = this.h[3];
    let e = this.h[4];
    let f = this.h[5];
    let g = this.h[6];
    let h = this.h[7];
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = ((e & f) ^ (~e & g)) >>> 0;
      const temp1 = (h + s1 + ch + this.k[i] + w[i]) >>> 0;
      const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = ((a & b) ^ (a & c) ^ (b & c)) >>> 0;
      const temp2 = (s0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    this.h[0] = (this.h[0] + a) >>> 0;
    this.h[1] = (this.h[1] + b) >>> 0;
    this.h[2] = (this.h[2] + c) >>> 0;
    this.h[3] = (this.h[3] + d) >>> 0;
    this.h[4] = (this.h[4] + e) >>> 0;
    this.h[5] = (this.h[5] + f) >>> 0;
    this.h[6] = (this.h[6] + g) >>> 0;
    this.h[7] = (this.h[7] + h) >>> 0;
  };

  Sha256.prototype.update = function update(data) {
    let offset = 0;
    while (offset < data.length) {
      const take = Math.min(64 - this.blockLength, data.length - offset);
      this.block.set(data.subarray(offset, offset + take), this.blockLength);
      this.blockLength += take;
      offset += take;
      if (this.blockLength === 64) {
        this.compress(this.block);
        this.bytes += 64;
        this.blockLength = 0;
      }
    }
  };

  Sha256.prototype.hex = function hex() {
    const totalBits = (this.bytes + this.blockLength) * 8;
    const padded = new Uint8Array(this.blockLength < 56 ? 64 : 128);
    padded.set(this.block.subarray(0, this.blockLength));
    padded[this.blockLength] = 0x80;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 8, Math.floor(totalBits / 0x100000000));
    view.setUint32(padded.length - 4, totalBits >>> 0);
    this.compress(padded.subarray(0, 64));
    if (padded.length === 128) this.compress(padded.subarray(64));
    return Array.from(this.h, (word) => word.toString(16).padStart(8, "0")).join("");
  };

  const ABORTED = "aborted";
  function abortedError() {
    return Object.assign(new Error(ABORTED), { aborted: true });
  }

  /**
   * @param {object} options
   * @param {string} options.csrf
   * @param {typeof fetch} [options.fetchImpl]
   * @param {new () => XMLHttpRequest} [options.XMLHttpRequestImpl]
   * @param {Storage} [options.storage]  remembers upload sessions across reloads
   * @param {() => void} [options.onUnauthorized]
   */
  function create(options) {
    const csrf = options.csrf;
    const fetchImpl = options.fetchImpl || ((...args) => global.fetch(...args));
    const XhrImpl = options.XMLHttpRequestImpl || global.XMLHttpRequest;
    const storage = options.storage || global.sessionStorage;
    const onUnauthorized =
      options.onUnauthorized || (() => global.location.assign("/login"));
    const sessionExpired = "登录状态已失效，请重新登录。";
    let generation = 0;

    function storageKey(role, file) {
      return `genome-assembly-upload:${role}:${file.name}:${file.size}:${file.lastModified}`;
    }

    function newIdempotencyKey(seed) {
      if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
      return `idem-${Date.now()}-${seed}`;
    }

    /** Abort in-flight uploads: their callbacks and chunk loops stop at the next check. */
    function cancelUploads() {
      generation += 1;
    }

    async function api(url, requestOptions = {}) {
      const response = await fetchImpl(url, {
        credentials: "same-origin",
        ...requestOptions,
        headers: { "X-CSRF-Token": csrf, ...(requestOptions.headers || {}) },
      });
      if (response.status === 401) {
        onUnauthorized();
        throw new Error(sessionExpired);
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error || data.message || `请求失败（HTTP ${response.status}）。`);
      }
      return data;
    }

    function postJson(url, body) {
      return api(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    }

    function putChunk(uploadId, index, bytes, chunkGeneration, onProgress) {
      return new Promise((resolve, reject) => {
        const request = new XhrImpl();
        request.open("PUT", `/api/uploads/${encodeURIComponent(uploadId)}/chunks/${index}`);
        request.withCredentials = true;
        request.setRequestHeader("X-CSRF-Token", csrf);
        request.setRequestHeader("Content-Type", "application/octet-stream");
        request.upload.addEventListener("progress", (event) => {
          if (chunkGeneration === generation) onProgress(event.loaded || 0);
        });
        request.addEventListener("load", () => {
          if (chunkGeneration !== generation) {
            reject(abortedError());
            return;
          }
          if (request.status === 401) {
            onUnauthorized();
            reject(new Error(sessionExpired));
            return;
          }
          let data = {};
          try {
            data = JSON.parse(request.responseText);
          } catch (_error) {
            data = {};
          }
          if (request.status < 200 || request.status >= 300) {
            reject(new Error(data.error || `分片上传失败（HTTP ${request.status}）。`));
            return;
          }
          resolve(data);
        });
        request.addEventListener("error", () => reject(new Error("网络中断，请重试上传。")));
        request.addEventListener("abort", () => reject(abortedError()));
        request.send(bytes);
      });
    }

    async function ensureSession(role, file) {
      const key = storageKey(role, file);
      const existing = storage.getItem(key);
      if (existing) {
        const response = await fetchImpl(`/api/uploads/${encodeURIComponent(existing)}`, {
          credentials: "same-origin",
        });
        if (response.status === 401) {
          onUnauthorized();
          throw new Error(sessionExpired);
        }
        if (response.ok) {
          const data = await response.json();
          const upload = data.upload;
          if (
            upload &&
            upload.filename === file.name &&
            upload.size === file.size &&
            upload.status !== "consumed"
          ) {
            return upload;
          }
        }
        storage.removeItem(key);
      }
      const created = await api("/api/uploads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, size: file.size, role }),
      });
      storage.setItem(key, created.upload.id);
      return created.upload;
    }

    /** Upload one file in chunks (resuming received ones) and return its upload id. */
    async function uploadFile(role, file, onProgress = () => {}) {
      const uploadGeneration = generation;
      const upload = await ensureSession(role, file);
      if (uploadGeneration !== generation) throw abortedError();
      if (upload.status === "completed") return upload.id;
      const received = new Set(upload.received || []);
      const chunkSize = upload.chunk_size;
      const hasher = new Sha256();
      for (let index = 0; index < upload.chunk_count; index += 1) {
        if (uploadGeneration !== generation) throw abortedError();
        const startByte = index * chunkSize;
        const endByte = Math.min(file.size, startByte + chunkSize);
        const bytes = new Uint8Array(await file.slice(startByte, endByte).arrayBuffer());
        hasher.update(bytes);
        if (received.has(index)) {
          onProgress(endByte);
          continue;
        }
        await putChunk(upload.id, index, bytes, uploadGeneration, (loaded) =>
          onProgress(startByte + loaded)
        );
      }
      const completed = await api(`/api/uploads/${encodeURIComponent(upload.id)}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sha256: hasher.hex() }),
      });
      return completed.upload.id;
    }

    /** Forget the remembered session once a file has been consumed by a task. */
    function forgetSession(role, file) {
      storage.removeItem(storageKey(role, file));
    }

    return {
      api,
      postJson,
      uploadFile,
      cancelUploads,
      newIdempotencyKey,
      forgetSession,
      storageKey,
    };
  }

  global.UploadClient = { create, Sha256 };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = global.UploadClient;
  }
})(typeof window !== "undefined" ? window : globalThis);
