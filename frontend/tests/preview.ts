// Own the server in this process so teardown also works in restricted Windows shells.
export default async function startPreview() {
  const { preview } = await import("vite");
  const server = await preview({
    preview: { host: "127.0.0.1", port: 4173, strictPort: true },
  });
  return async () => {
    await server.close();
  };
}
