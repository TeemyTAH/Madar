import { createServer, request as httpRequest } from 'node:http'
import { request as httpsRequest } from 'node:https'
import { readFile, stat } from 'node:fs/promises'
import { extname, resolve, sep } from 'node:path'

const distDirectory = resolve(process.cwd(), 'dist')
const apiOrigin = new URL(process.env.MADAR_API_ORIGIN || 'https://madar2-production.up.railway.app')
if (!['http:', 'https:'].includes(apiOrigin.protocol)) {
  throw new Error('MADAR_API_ORIGIN must use http or https')
}
const contentTypes = {
  '.css': 'text/css; charset=utf-8',
  '.gif': 'image/gif',
  '.html': 'text/html; charset=utf-8',
  '.ico': 'image/x-icon',
  '.jpeg': 'image/jpeg',
  '.jpg': 'image/jpeg',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.otf': 'font/otf',
  '.pdf': 'application/pdf',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.txt': 'text/plain; charset=utf-8',
  '.ttf': 'font/ttf',
  '.webp': 'image/webp',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.xml': 'application/xml; charset=utf-8',
}

function optionValue(name) {
  const args = process.argv.slice(2)
  const index = args.indexOf(name)
  if (index >= 0 && args[index + 1]) return args[index + 1]
  const inline = args.find((arg) => arg.startsWith(`${name}=`))
  return inline?.slice(name.length + 1)
}

const host = optionValue('--host') || process.env.HOST || '0.0.0.0'
const port = Number(optionValue('--port') || process.env.PORT || 4173)

if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error(`Invalid port: ${port}`)
}

async function readBuiltFile(pathname) {
  const filePath = resolve(distDirectory, `.${pathname}`)
  if (filePath !== distDirectory && !filePath.startsWith(`${distDirectory}${sep}`)) {
    return { status: 403, body: Buffer.from('Forbidden'), contentType: 'text/plain; charset=utf-8' }
  }

  try {
    const details = await stat(filePath)
    const target = details.isDirectory() ? resolve(filePath, 'index.html') : filePath
    const targetDetails = await stat(target)
    if (!targetDetails.isFile()) throw new Error('Not a file')
    return {
      status: 200,
      body: await readFile(target),
      contentType: contentTypes[extname(target).toLowerCase()] || 'application/octet-stream',
    }
  } catch {
    // Client-side routes should load the SPA entry point; missing asset files should stay 404.
    if (extname(pathname)) {
      return { status: 404, body: Buffer.from('Not found'), contentType: 'text/plain; charset=utf-8' }
    }
    try {
      return {
        status: 200,
        body: await readFile(resolve(distDirectory, 'index.html')),
        contentType: contentTypes['.html'],
      }
    } catch {
      return { status: 503, body: Buffer.from('Frontend build is missing'), contentType: 'text/plain; charset=utf-8' }
    }
  }
}

const server = createServer(async (request, response) => {
  let pathname
  try {
    pathname = decodeURIComponent(new URL(request.url || '/', 'http://localhost').pathname)
  } catch {
    response.writeHead(400)
    response.end()
    return
  }

  // Forward API traffic to FastAPI before the static server handles methods.
  if (pathname === '/health' || pathname === '/api/v1' || pathname.startsWith('/api/v1/')) {
    const upstreamUrl = new URL(request.url || '/', apiOrigin)
    const transport = upstreamUrl.protocol === 'https:' ? httpsRequest : httpRequest
    const headers = { ...request.headers, host: upstreamUrl.host }
    const upstreamRequest = transport(upstreamUrl, { method: request.method, headers }, (upstreamResponse) => {
      response.writeHead(upstreamResponse.statusCode || 502, upstreamResponse.headers)
      upstreamResponse.pipe(response)
    })

    upstreamRequest.on('error', (error) => {
      console.error('Madar API proxy failed: ' + error.message)
      if (!response.headersSent) {
        const body = Buffer.from(JSON.stringify({ detail: 'Madar API is temporarily unavailable' }))
        response.writeHead(502, {
          'Content-Length': body.length,
          'Content-Type': 'application/json; charset=utf-8',
          'Cache-Control': 'no-store',
        })
        response.end(body)
      } else {
        response.destroy(error)
      }
    })

    request.pipe(upstreamRequest)
    return
  }

  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' })
    response.end()
    return
  }

  const result = await readBuiltFile(pathname)
  response.writeHead(result.status, {
    'Cache-Control': 'no-store',
    'Content-Length': result.body.length,
    'Content-Type': result.contentType,
    'X-Content-Type-Options': 'nosniff',
  })
  response.end(request.method === 'HEAD' ? undefined : result.body)
})

server.listen(port, host, () => {
  console.log(`Madar frontend listening on ${host}:${port}`)
})
