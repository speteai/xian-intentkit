// Package xian exposes the fork's Python Xian tools to v4 team agents.
package xian

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"strings"

	"github.com/crestalnetwork/intentkit/server/tool"
)

//go:embed xian.jpg
var icon []byte

// Regenerate with REDIS_HOST=localhost python scripts/xian_bridge.py --catalog.
//
//go:embed catalog.json
var catalog []byte

type definition struct {
	Name        string
	Description string
	Parameters  struct {
		Properties map[string]any
		Required   []string
	}
}

func init() {
	var defs []definition
	if err := json.Unmarshal(catalog, &defs); err != nil {
		panic(err)
	}
	ts := &tool.Toolset{Name: "xian", Title: "Xian", Tags: []string{"Crypto", "Xian"}, Wallet: true,
		Description: "Xian balances, events, contracts, transfers and DEX trades.", Icon: "xian.jpg", IconData: icon, Available: Available}
	for _, d := range defs {
		ts.Tools = append(ts.Tools, d.build())
	}
	tool.Register(ts)
}

func (d definition) build() *tool.Tool {
	params := d.Parameters
	params.Properties["wallet_address"] = map[string]any{"type": "string", "description": "The Xian public key of the team wallet to use."}
	spec := tool.Spec{Name: d.Name, Title: strings.ReplaceAll(strings.TrimPrefix(d.Name, "xian_"), "_", " "), Description: d.Description, TeamOnly: true}
	return tool.NewDynamic(spec, params.Properties, append(params.Required, "wallet_address"), func(ctx context.Context, input []byte) (tool.Result, error) {
		var args map[string]json.RawMessage
		if err := json.Unmarshal(input, &args); err != nil {
			return tool.Result{}, err
		}
		var address string
		if json.Unmarshal(args["wallet_address"], &address) != nil || address == "" {
			return tool.Result{}, errors.New("wallet_address is required")
		}
		delete(args, "wallet_address")
		result, err := invoke(ctx, address, d.Name, args)
		if err != nil {
			return tool.Result{}, err
		}
		if strings.HasPrefix(result, "tool error: ") || strings.HasPrefix(result, "validation error: ") {
			return tool.Result{}, errors.New(strings.TrimPrefix(result, "tool error: "))
		}
		return tool.Text(result), nil
	})
}
