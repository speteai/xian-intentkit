package wallets

import (
	"crypto/ed25519"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"slices"

	"github.com/hack-fan/x/xerr"

	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/secret"
)

// Xian networks use deployment-configured RPCs, never the EVM resolver.
var xianNetworks = []string{"xian-localnet", "xian-devnet", "xian-testnet", "xian-mainnet"}

func (m *Manager) creationNetwork(in CreateInput) (*Network, error) {
	id := in.NetworkID
	if in.Provider != models.WalletProviderXian {
		if id == "" {
			id = models.DefaultNetworkID
		}
		return m.Network(id)
	}
	if id == "" {
		id = xianNetworks[0]
	}
	if !IsXianNetwork(id) {
		return nil, xerr.New(http.StatusBadRequest, "BadNetworkID", "Choose a Xian network for this wallet.")
	}
	return &Network{ID: id}, nil
}

func provisionXian(w *models.TeamWallet) error {
	if !secret.Enabled() {
		return xerr.New(http.StatusServiceUnavailable, "EncryptionRequired", "Configure ENCRYPTION_KEYS before creating a Xian wallet.")
	}
	public, private, err := ed25519.GenerateKey(nil)
	if err != nil {
		return err
	}
	address := hex.EncodeToString(public)
	payload, err := json.Marshal(map[string]string{"private_key": hex.EncodeToString(private.Seed())})
	if err != nil {
		return err
	}
	w.XianWalletAddress = &address
	w.WalletData = models.Secret(payload)
	return nil
}

func IsXianNetwork(id string) bool { return slices.Contains(xianNetworks, id) }
