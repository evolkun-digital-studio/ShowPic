/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: true,
  images: { unoptimized: true }, // images are pre-signed storage URLs
};
export default nextConfig;
