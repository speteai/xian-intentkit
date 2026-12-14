package agents

import (
	"github.com/stretchr/testify/require"
	"testing"

	"github.com/crestalnetwork/intentkit/server/models"
	_ "github.com/crestalnetwork/intentkit/server/toolsets/xian"
)

func TestXianAgent(t *testing.T) {
	env := newEnv(t)
	grant := fields(t, map[string]any{"name": "Trader", "toolsets": []string{"xian"}})
	require.NoError(t, env.DB.Create(&models.TeamWallet{ID: "evm", TeamID: "t1", Name: "evm", WalletProvider: "native"}).Error)
	_, err := Create(t.Context(), env, "u1", "t1", grant)
	require.Equal(t, "Web3ToolsRequireWallet", errKey(err))
	require.NoError(t, env.DB.Create(&models.TeamWallet{ID: "xian", TeamID: "t1", Name: "xian", WalletProvider: "xian"}).Error)
	env.Config.XianAgentLogoURL = "http://localhost:8000/tools/xian/xian.jpg"
	agent, err := Create(t.Context(), env, "u1", "t1", grant)
	require.NoError(t, err)
	require.NotNil(t, agent.Picture)
	require.Equal(t, "http://localhost:8000/tools/xian/xian.jpg", *agent.Picture)
}
