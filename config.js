require('dotenv').config();

module.exports = {
  target: process.env.BASE_URL || 'https://sdcdefesa.azurewebsites.net',
  credentials: {
    user: process.env.TEST_USER,
    password: process.env.TEST_PASSWORD,
  },
  thresholds: {
    p99: 2000,
    p95: 1000,
    errorRate: 1,
  },
};
