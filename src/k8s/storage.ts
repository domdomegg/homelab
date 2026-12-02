import {readFileSync} from 'node:fs';
import * as path from 'node:path';
import * as k8s from '@pulumi/kubernetes';
import {provider} from './provider';
import env from '../env/prod';

export const haDataPvc = new k8s.core.v1.PersistentVolumeClaim('ha-data-pvc', {
	metadata: {
		name: 'ha-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '50Gi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const haConfigmap = new k8s.core.v1.ConfigMap('ha-configmap', {
	metadata: {
		name: 'ha-configmap',
	},
	data: {
		// Keep DEFAULT CONFIG section up to date with https://github.com/home-assistant/core/blob/master/homeassistant/config.py#L89
		'configuration.yaml': `# This file is managed from K8s

### DEFAULT CONFIG ###

# Loads default set of integrations. Do not remove.
default_config:

# Load frontend themes from the themes folder
frontend:
  themes: !include_dir_merge_named themes

automation: !include automations.yaml
script: !include scripts.yaml
scene: !include scenes.yaml

### CUSTOM CONFIG ###

# Set up Alexa integration
# https://www.home-assistant.io/integrations/alexa.smart_home/
alexa:
  smart_home:
    filter:
      include_entity_globs:
        - "light.*_lights"

# Save the audio of every voice pipeline run, for evaluating STT models and
# collecting wake word training data. Excluded from backups (see backup.ts).
# https://www.home-assistant.io/integrations/assist_pipeline/
assist_pipeline:
  debug_recording_dir: /config/assist_recordings
`,
	},
}, {provider});

export const mosquittoConfigmap = new k8s.core.v1.ConfigMap('mosquitto-configmap', {
	metadata: {
		name: 'mosquitto-configmap',
	},
	data: {
		'mosquitto.conf': `# This file is managed from K8s
persistence true
persistence_location /mosquitto/data/
allow_anonymous true
listener 1883
`,
	},
}, {provider});

// Mosquitto holds the retained HA discovery configs Zigbee2MQTT publishes on startup.
// Without this, a mosquitto restart wipes them and HA marks every Zigbee entity
// unavailable the next time HA restarts.
export const mosquittoDataPvc = new k8s.core.v1.PersistentVolumeClaim('mosquitto-data-pvc', {
	metadata: {
		name: 'mosquitto-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const zigbee2mqttDataPvc = new k8s.core.v1.PersistentVolumeClaim('zigbee2mqtt-data-pvc', {
	metadata: {
		name: 'zigbee2mqtt-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const ddclientConfigmap = new k8s.core.v1.ConfigMap('ddclient-configmap', {
	metadata: {
		name: 'ddclient-configmap',
	},
	data: {
		'ddclient.conf': `# This file is managed from K8s
daemon=3600
usev6=webv6,webv6=ipify-ipv6
protocol=porkbun
verbose=yes
debug=yes
apikey=${env.PORKBUN_API_KEY}
secretapikey=${env.PORKBUN_SECRET_API_KEY}
${env.BASE_DOMAIN}
`,
	},
}, {provider});

export const whisperDataPvc = new k8s.core.v1.PersistentVolumeClaim('whisper-data-pvc', {
	metadata: {
		name: 'whisper-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '5Gi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const starlingBankMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('starling-bank-mcp-data-pvc', {
	metadata: {
		name: 'starling-bank-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const mcpAggregatorDataPvc = new k8s.core.v1.PersistentVolumeClaim('mcp-aggregator-data-pvc', {
	metadata: {
		name: 'mcp-aggregator-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const openfoodfactsMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('openfoodfacts-mcp-data-pvc', {
	metadata: {
		name: 'openfoodfacts-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const olioVolunteerMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('olio-volunteer-mcp-data-pvc', {
	metadata: {
		name: 'olio-volunteer-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const haMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('ha-mcp-data-pvc', {
	metadata: {
		name: 'ha-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

export const airtableMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('airtable-mcp-data-pvc', {
	metadata: {
		name: 'airtable-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

// Per-user WhatsApp store for the WhatsApp MCP (domdomegg/whatsapp-mcp-extended fork).
// Holds store/<user>/ (whatsmeow session + message history) for each self-served user,
// keyed on MCP_USER_ID. Sized for message-history sync across a couple of accounts.
export const whatsappMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('whatsapp-mcp-data-pvc', {
	metadata: {
		name: 'whatsapp-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '5Gi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

// Credential store for the Google Workspace MCP (taylorwilsdon/google_workspace_mcp).
// OAuth 2.1 multi-user mode persists each self-served user's Google tokens here.
export const googleWorkspaceMcpDataPvc = new k8s.core.v1.PersistentVolumeClaim('google-workspace-mcp-data-pvc', {
	metadata: {
		name: 'google-workspace-mcp-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '100Mi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

// The cluster's OIDC discovery document, served by the oidc-discovery app so
// AWS IAM can federate against service account tokens without exposing the
// apiserver (which runs with --anonymous-auth=false anyway).
//
// Only the discovery document is static (it's derived from BASE_DOMAIN and
// contains no key material); the JWKS it points at is fetched live from the
// apiserver by the app's init container, so key rotation can't desync it.
//
// Requires the k3s apiserver to issue tokens with the public issuer:
//   /etc/rancher/k3s/config.yaml:
//     kube-apiserver-arg:
//       - service-account-issuer=https://k8s-oidc.<BASE_DOMAIN>
//       - service-account-issuer=https://kubernetes.default.svc.cluster.local
export const oidcDiscoveryConfigmap = new k8s.core.v1.ConfigMap('oidc-discovery-config', {
	metadata: {
		name: 'oidc-discovery-config',
	},
	data: {
		'openid-configuration': JSON.stringify({
			issuer: `https://k8s-oidc.${env.BASE_DOMAIN}`,
			jwks_uri: `https://k8s-oidc.${env.BASE_DOMAIN}/openid/v1/jwks`,
			response_types_supported: ['id_token'],
			subject_types_supported: ['public'],
			id_token_signing_alg_values_supported: ['RS256'],
		}),
		'nginx.conf': `server {
  listen 80;
  listen [::]:80;
  default_type application/json;
  root /data;
}
`,
	},
}, {provider});

export const personalAgentDataPvc = new k8s.core.v1.PersistentVolumeClaim('personal-agent-data-pvc', {
	metadata: {
		name: 'personal-agent-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				// The agent's home: its git checkout, its Claude Code credential and
				// session transcripts, and npm's cache. Transcripts are the bulk and
				// grow with every conversation, so this is sized to not need
				// revisiting — the node has ~230Gi with ~67Gi claimed.
				//
				// Do not edit this value on a live agent. replaceOnChanges below
				// replaces the PVC on any spec change, deleteBeforeReplace destroys
				// the old one first, and local-path reclaims Delete without
				// supporting expansion — so a resize silently discards the
				// credential and every transcript. Rebuild deliberately instead.
				storage: '50Gi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});

// The Voice PE receiver's script (see the vpe-receiver app), run with `uv run`
export const vpeReceiverConfigmap = new k8s.core.v1.ConfigMap('vpe-receiver-configmap', {
	metadata: {
		name: 'vpe-receiver-configmap',
	},
	data: {
		'vpe-receiver.py': readFileSync(path.join(__dirname, 'vpe-receiver.py'), 'utf8'),
	},
}, {provider});

// Wake word audio from the Voice PEs: lossless and bulky, so deliberately not backed up (see backup.ts).
// Stereo 32-bit FLAC of real Voice PE audio is ~80 KB/s, so a 20 s wake window is ~1.6 MB; a wake capture is ~0.2 MB.
// 20Gi is ~12,000 windows: ~6 weeks at the 275 wakes/day of a heavy rig day, months at normal use. local-path
// doesn't enforce this, so the receiver stops saving at QUOTA_GB (keep the two in step) or under 10 GB free on the node.
export const vpeReceiverDataPvc = new k8s.core.v1.PersistentVolumeClaim('vpe-receiver-data-pvc', {
	metadata: {
		name: 'vpe-receiver-data-pvc',
		annotations: {
			'pulumi.com/skipAwait': 'true',
		},
	},
	spec: {
		accessModes: ['ReadWriteOnce'],
		resources: {
			requests: {
				storage: '20Gi',
			},
		},
	},
}, {provider, replaceOnChanges: ['*'], deleteBeforeReplace: true});
