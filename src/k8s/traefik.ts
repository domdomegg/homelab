import * as k8s from '@pulumi/kubernetes';
import {provider} from './provider';

const namespace = new k8s.core.v1.Namespace('traefik-namespace', {
	metadata: {
		name: 'traefik',
	},
}, {provider});

// The chart's CRDs (Middleware etc.) are installed on first install only: Helm never
// upgrades them. If a chart bump needs newer CRDs, apply them by hand:
// `helm show crds traefik --repo https://traefik.github.io/charts --version <v> | kubectl apply --server-side -f -`
// (The separate traefik-crds chart would avoid this, but its release is over Helm's 1MB limit.)
export const traefik = new k8s.helm.v3.Release('traefik', {
	chart: 'traefik',
	// renovate: datasource=helm depName=traefik registryUrl=https://traefik.github.io/charts
	version: '42.4.1',
	repositoryOpts: {
		repo: 'https://traefik.github.io/charts',
	},
	namespace: namespace.metadata.name,
	values: {
		ingressClass: {
			name: 'traefik',
			isDefaultClass: true,
		},
		ports: {
			web: {
				http: {
					redirections: {
						entryPoint: {to: 'websecure', scheme: 'https', permanent: true},
					},
				},
				// Leaves /.well-known/acme-challenge/ out of the redirect above, so
				// Traefik's own HTTP-01 challenge is answered over plain HTTP
				allowACMEByPass: true,
				transport: {
					// The 60s default caps the whole request, cutting off websockets
					// (Home Assistant, tunnel.mcp.*), SSE streams (MCP) and slow uploads
					respondingTimeouts: {readTimeout: 0},
				},
			},
			websecure: {
				transport: {
					respondingTimeouts: {readTimeout: 0},
				},
			},
		},
		// klipper (k3s servicelb) binds this to the node's 80/443. The IPv4 relay forwards
		// raw TCP to the node's IPv6, so IPv6 is all that's needed.
		service: {
			spec: {
				ipFamilies: ['IPv6'],
			},
		},
		api: {
			dashboard: false,
		},
		// Traefik gets the Let's Encrypt certificates itself (HTTP-01 on the web entrypoint;
		// allowACMEByPass above keeps the challenge path out of the HTTPS redirect). Ingresses
		// opt in with the router.tls.certresolver annotation (see services.ts).
		certificatesResolvers: {
			letsencrypt: {
				acme: {
					email: 'domdomegg+letsencrypt@gmail.com',
					storage: '/data/acme.json',
					httpChallenge: {entryPoint: 'web'},
					// caServer: 'https://acme-staging-v02.api.letsencrypt.org/directory',
				},
			},
		},
		// acme.json must survive restarts, or every restart re-issues all certificates
		persistence: {
			enabled: true,
			size: '128Mi',
			path: '/data',
		},
		// local-path volumes are root-owned hostPath dirs (fsGroup is ignored), and Traefik
		// runs as 65532 and refuses an acme.json that isn't mode 600
		deployment: {
			initContainers: [{
				name: 'acme-permissions',
				image: 'busybox:1.37',
				command: ['sh', '-c', 'touch /data/acme.json && chmod 600 /data/acme.json && chown -R 65532:65532 /data'],
				securityContext: {runAsUser: 0, runAsNonRoot: false},
				volumeMounts: [{name: 'data', mountPath: '/data'}],
			}],
		},
	},
}, {provider});
