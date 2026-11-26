#!/usr/bin/env bash
# Publish the Migration Console through CloudFront (HTTPS), for Cockroach Labs users.
# Run it yourself after reviewing it:   bash ~/migration-console/tools/aws-demo-publish.sh
#
# What it does
#   1. creates a CloudFront distribution: HTTPS for viewers, no caching, origin = the demo EC2
#      instance on port 8790, with a secret X-MM-Origin header the console requires
#   2. waits until CloudFront has deployed (3-10 minutes)
#   3. tells the console its public host and makes it listen on the instance's network
#      interface (the security group only lets CloudFront's address range reach port 8790,
#      and requests without the secret header are refused)
#
# Undo: aws-demo-publish.sh unpublish   (console back to localhost-only; distribution disabled)
set -euo pipefail
. ~/.mm-lab/aws-demo.env; . ~/.mm-lab/aws-demo.secrets
export AWS_REGION=us-east-1
r() { ssh -i "${MM_DEMO_KEY:-$HOME/.ssh/mm-demo.pem}" -o ConnectTimeout=10 "ubuntu@$EIP" "$@"; }

if [ "${1:-}" = unpublish ]; then
  r 'rm -f ~/.config/systemd/user/mm-console.service.d/public.conf; systemctl --user daemon-reload; systemctl --user restart mm-console'
  echo "console is localhost-only again"
  if [ -n "${CFID:-}" ]; then
    etag=$(aws cloudfront get-distribution-config --id "$CFID" --query ETag --output text)
    aws cloudfront get-distribution-config --id "$CFID" --query DistributionConfig --output json | python3 -c 'import json,sys;d=json.load(sys.stdin);d["Enabled"]=False;print(json.dumps(d))' > /tmp/cf-off.json
    aws cloudfront update-distribution --id "$CFID" --if-match "$etag" --distribution-config file:///tmp/cf-off.json >/dev/null; rm -f /tmp/cf-off.json
    echo "distribution $CFID disabled (delete it in the console once it shows Disabled)"
  fi
  exit 0
fi

if [ -z "${CFID:-}" ]; then
  cfg=$(mktemp); trap 'rm -f "$cfg"' EXIT
  cat > "$cfg" <<EOF
{"DistributionConfig": {
  "CallerReference": "mm-console-$(date +%s)",
  "Comment": "mm-console-demo: Migration Console (Oracle to CockroachDB)",
  "Enabled": true, "PriceClass": "PriceClass_100", "HttpVersion": "http2", "IsIPV6Enabled": true,
  "Origins": {"Quantity": 1, "Items": [{"Id": "mm-console-ec2", "DomainName": "$EC2DNS",
    "CustomOriginConfig": {"HTTPPort": 8790, "HTTPSPort": 443, "OriginProtocolPolicy": "http-only",
      "OriginSslProtocols": {"Quantity": 1, "Items": ["TLSv1.2"]}, "OriginReadTimeout": 60, "OriginKeepaliveTimeout": 5},
    "CustomHeaders": {"Quantity": 1, "Items": [{"HeaderName": "X-MM-Origin", "HeaderValue": "$ORIGIN_SECRET"}]}}]},
  "DefaultCacheBehavior": {"TargetOriginId": "mm-console-ec2", "ViewerProtocolPolicy": "redirect-to-https",
    "AllowedMethods": {"Quantity": 7, "Items": ["GET","HEAD","OPTIONS","PUT","POST","PATCH","DELETE"],
      "CachedMethods": {"Quantity": 2, "Items": ["GET","HEAD"]}},
    "CachePolicyId": "4135ea2d-6df8-44a3-9df3-4b5a84be39ad",
    "OriginRequestPolicyId": "b689b0a8-53d0-40ab-baf2-68738e2966ac", "Compress": true}},
 "Tags": {"Items": [{"Key": "Owner", "Value": "$USER"}, {"Key": "Purpose", "Value": "migration-console-demo"},
                    {"Key": "Name", "Value": "mm-console-demo"}]}}
EOF
  out=$(aws cloudfront create-distribution-with-tags --distribution-config-with-tags "file://$cfg" --output json)
  CFID=$(echo "$out" | python3 -c 'import json,sys;print(json.load(sys.stdin)["Distribution"]["Id"])')
  CFDOM=$(echo "$out" | python3 -c 'import json,sys;print(json.load(sys.stdin)["Distribution"]["DomainName"])')
  printf 'CFID=%s\nCFDOM=%s\n' "$CFID" "$CFDOM" >> ~/.mm-lab/aws-demo.env
  echo "created distribution $CFID (https://$CFDOM)"
fi

echo "waiting for CloudFront to deploy (3-10 minutes)..."
aws cloudfront wait distribution-deployed --id "$CFID"

r "umask 077; cat > ~/.config/systemd/user/mm-console.service.d/public.conf <<EOF
[Service]
Environment=MM_CONSOLE_PUBLIC_ORIGIN=$CFDOM
Environment=MM_CONSOLE_SECURE_COOKIE=1
ExecStart=
ExecStart=/usr/bin/python3 %h/Migration-Method/tools/console/server.py --host 0.0.0.0 --port 8790
EOF
systemctl --user daemon-reload && systemctl --user restart mm-console && sleep 2 && systemctl --user is-active mm-console"

echo -n "checking https://$CFDOM ... "
for _ in $(seq 1 30); do curl -s "https://$CFDOM/api/setup" | grep -q '"mode": "sandbox"' && break; sleep 5; done
curl -s "https://$CFDOM/api/setup"; echo
echo -n "direct access to the instance (should be blocked): "
curl -s -m 5 -o /dev/null -w '%{http_code}\n' "http://$EIP:8790/api/setup" || echo "blocked (no response)"
echo
echo "Console:      https://$CFDOM"
echo "Invite code:  $INVITE   (share it in a Cockroach Labs Slack channel; sign-up also requires an @cockroachlabs.com email)"
echo "First visit creates the admin account: do that yourself before sharing the link."
