package x402

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/rs/xid"

	"github.com/crestalnetwork/intentkit/server/tool"
	"github.com/crestalnetwork/intentkit/server/toolsets/xian"
)

type xianInput struct {
	WalletAddress  string            `json:"wallet_address" description:"Xian public key of the team wallet."`
	Method         string            `json:"method" description:"GET or POST."`
	URL            string            `json:"url" description:"Exact URL of the resource to pay for."`
	Asset          string            `json:"asset" description:"Expected Xian token contract, e.g. currency."`
	PayTo          string            `json:"pay_to" description:"Expected seller address."`
	MaxAmount      string            `json:"max_amount" description:"Maximum payment in decimal token units."`
	Headers        map[string]string `json:"headers,omitempty"`
	Data           any               `json:"data,omitempty"`
	IdempotencyKey string            `json:"idempotency_key,omitempty"`
}

var payXian = tool.New(tool.Spec{
	Name: "x402_pay_xian", Title: "Pay with Xian", TeamOnly: true, Available: xian.Available,
	Description: "Pay an exact Xian x402 challenge. Confirm the resource, token, seller and spending cap before paying.",
}, func(ctx context.Context, in xianInput) (tool.Result, error) {
	if in.Asset == "" || in.PayTo == "" || in.MaxAmount == "" {
		return tool.Result{}, errors.New("asset, pay_to and max_amount are required")
	}
	env := tool.ScopeFrom(ctx).Env
	p := payment{toolName: "x402_pay_xian", log: logger(env), args: httpArgs{URL: in.URL, Method: in.Method, Headers: in.Headers, Data: in.Data}}
	client, err := guardedClient(env, p.args.timeout())
	if err != nil {
		return tool.Result{}, err
	}
	// A signed permit is for the original resource only.
	client.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	if in.IdempotencyKey == "" {
		in.IdempotencyKey = xid.New().String()
	}
	headers := map[string]string{"Idempotency-Key": in.IdempotencyKey}
	req, err := p.args.newRequest(ctx, headers)
	if err != nil {
		return tool.Result{}, err
	}
	req.Header.Del("Payment-Signature")
	req.Header.Del("X-Payment")
	resp, err := client.Do(req)
	if err != nil {
		return tool.Result{}, p.args.requestError(err)
	}
	if resp.StatusCode != http.StatusPaymentRequired {
		return p.finish(ctx, resp)
	}
	signature, err := signChallenge(ctx, in, resp)
	if err != nil {
		return tool.Result{}, err
	}
	p.xianPayment = decodeHeaderJSON(signature)
	if p.xianPayment == nil {
		return tool.Result{}, errors.New("invalid Xian payment response")
	}
	headers["Payment-Signature"] = signature
	retry, err := p.args.newRequest(ctx, headers)
	if err != nil {
		return tool.Result{}, err
	}
	retry.Header.Del("X-Payment")
	resp, err = client.Do(retry)
	if err != nil {
		return tool.Result{}, p.args.requestError(err)
	}
	return p.finish(ctx, resp)
})

func signChallenge(ctx context.Context, in xianInput, resp *http.Response) (string, error) {
	defer resp.Body.Close()
	raw := headerBytes(resp.Header.Get("Payment-Required"))
	if len(raw) == 0 {
		body, err := readBody(resp, maxBodyRead)
		if err != nil {
			return "", err
		}
		raw = []byte(body)
	}
	if !json.Valid(raw) {
		return "", errors.New("invalid Xian payment challenge")
	}
	return xian.SignPayment(ctx, in.WalletAddress, map[string]any{
		"challenge": json.RawMessage(raw), "asset": in.Asset, "pay_to": in.PayTo, "max_amount": in.MaxAmount, "resource": in.URL,
	})
}
