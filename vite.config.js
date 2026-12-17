import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const rootDir = path.dirname(fileURLToPath(import.meta.url));

function readBody(req, limit = 32_000) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(new Error("too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function runInquiry(requestPath, body) {
  return new Promise((resolve, reject) => {
    const env = { PYTHONIOENCODING: "utf-8" };
    for (const [key, value] of Object.entries(process.env)) {
      if (typeof value === "string") env[key] = value;
    }
    const child = spawn("python", ["inquiry_dev.py"], {
      cwd: path.join(rootDir, "api"),
      env,
      windowsHide: true,
    });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error("timeout"));
    }, 25_000);
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code !== 0) {
        reject(new Error(stderr || `inquiry dev exited ${code}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout));
      } catch (error) {
        reject(error);
      }
    });
    child.stdin.end(JSON.stringify({ path: requestPath, body }));
  });
}

function inquiryDevApi() {
  return {
    name: "inquiry-dev-api",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const url = req.url || "";
        if (!url.startsWith("/api/inquiry")) return next();
        if (req.method === "OPTIONS") {
          res.statusCode = 204;
          res.end();
          return;
        }
        try {
          const raw = await readBody(req);
          const body = raw ? JSON.parse(raw) : {};
          const result = await runInquiry(url.split("?")[0], body);
          res.statusCode = result.status || 502;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify(result.payload ?? { ok: false }));
        } catch {
          res.statusCode = 502;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify({ ok: false }));
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), inquiryDevApi()],
  server: {
    port: 5174,
    open: false,
    proxy: {
      "/api": {
        target: "https://maxxon-cehvcfazbjhhdwbb.eastus-01.azurewebsites.net",
        changeOrigin: true,
      },
    },
  },
});
