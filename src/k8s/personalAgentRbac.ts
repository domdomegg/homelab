import * as k8s from '@pulumi/kubernetes';
import {provider} from './provider';

// personal-agent only takes voice requests from Home Assistant. HA sends its own
// short-lived service account token, and personal-agent asks the API server
// whether it's genuine (a TokenReview). This role allows only that and access
// reviews: it can't read or change anything else in the cluster.
new k8s.rbac.v1.ClusterRoleBinding('personal-agent-token-review', {
	metadata: {name: 'personal-agent-token-review'},
	roleRef: {
		apiGroup: 'rbac.authorization.k8s.io',
		kind: 'ClusterRole',
		name: 'system:auth-delegator',
	},
	subjects: [{
		kind: 'ServiceAccount',
		name: 'personal-agent',
		namespace: 'default',
	}],
}, {provider});
