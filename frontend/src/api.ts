export const token = () => sessionStorage.getItem('pi-life-token') || ''
export async function api<T>(path:string, options:RequestInit = {}):Promise<T> {
  const headers = new Headers(options.headers)
  if (token()) headers.set('Authorization', `Bearer ${token()}`)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const response = await fetch(`/api${path}`, {...options, headers})
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event('locked'))
    const body = await response.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : response.status === 422 ? 'Please check the fields and try again.' : 'Something went wrong. Please try again.')
  }
  return response.json()
}
