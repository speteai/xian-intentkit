package xian

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/tool"
	"github.com/crestalnetwork/intentkit/server/wallets"
)

func Available(_ *tool.Env) bool { return os.Getenv("XIAN_BRIDGE") != "" }

type request struct {
	Name          string `json:"name"`
	Network       string `json:"network"`
	WalletAddress string `json:"wallet_address"`
	PrivateKey    string `json:"private_key"`
	Arguments     any    `json:"arguments"`
}

func invoke(ctx context.Context, address, name string, args any) (string, error) {
	s := tool.ScopeFrom(ctx)
	if !s.IsOwnTeam {
		return "", wallets.ErrSigningNotAllowed
	}
	var w models.TeamWallet
	err := s.Env.DB.WithContext(ctx).Where("team_id = ? AND wallet_provider = ? AND xian_wallet_address = ?", s.AgentTeamID(), models.WalletProviderXian, address).Take(&w).Error
	if err != nil {
		return "", errors.New("Xian wallet unavailable for this team")
	}
	var key struct {
		PrivateKey string `json:"private_key"`
	}
	if ok, err := w.DecodeWalletData(&key); err != nil || !ok || key.PrivateKey == "" {
		return "", errors.New("invalid Xian wallet")
	}
	return run(ctx, request{Name: name, Network: w.Network(), WalletAddress: address, PrivateKey: key.PrivateKey, Arguments: args})
}

// Send the seed on a private stdin pipe. Never log the input or forward Python
// diagnostics (which can include request data) to the agent.
func run(ctx context.Context, r request) (string, error) {
	script := os.Getenv("XIAN_BRIDGE")
	if script == "" {
		return "", tool.ErrUnavailable
	}
	input, err := json.Marshal(r)
	if err != nil {
		return "", err
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python3", "-I", script)
	cmd.Stdin = bytes.NewReader(input)
	cmd.Env = []string{"REDIS_HOST=localhost", "PYTHON_DOTENV_DISABLED=1", "PATH=" + os.Getenv("PATH")}
	for _, entry := range os.Environ() {
		if strings.HasPrefix(entry, "XIAN_") {
			cmd.Env = append(cmd.Env, entry)
		}
	}
	out, err := cmd.Output()
	if err != nil {
		return "", errors.New("Xian SDK call failed. Check network settings and transaction status before retrying")
	}
	var result string
	if json.Unmarshal(out, &result) != nil || strings.Contains(result, r.PrivateKey) {
		return "", errors.New("invalid Xian SDK response")
	}
	return result, nil
}

// SignPayment signs an x402 challenge only after the SDK checks the buyer's terms.
func SignPayment(ctx context.Context, address string, terms map[string]any) (string, error) {
	return invoke(ctx, address, "sign_x402", terms)
}
