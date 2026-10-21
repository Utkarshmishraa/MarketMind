import net from "node:net";

const port = Number.parseInt(process.env.PORT ?? "3000", 10);
const host = "127.0.0.1";

const probe = net.createServer();

probe.once("error", (error) => {
	if (error && error.code === "EADDRINUSE") {
		console.error(`[mia-web] Port ${port} is already in use. A dev server is likely already running.`);
		console.error("[mia-web] Reuse the running server, or stop it first with scripts/stop.ps1.");
		process.exit(1);
	}
	console.error("[mia-web] Failed to probe dev-server port:", error);
	process.exit(1);
});

probe.once("listening", () => {
	probe.close(() => process.exit(0));
});

probe.listen(port, host);
